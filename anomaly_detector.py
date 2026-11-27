"""
Isolation Forest anomaly detection with source identification.

What this script does (batch / offline):
  1. Trains an Isolation Forest on the building data.
  2. Writes the model's decisions back into cleaned_commercial_building_power.csv
     (anomaly_flag, is_anomaly, circuit, smart_recommendation), so the API and the
     dashboard show what the MODEL detected rather than the injected labels.
  3. Exports the flagged rows to detected_anomalies_with_sources.csv.
  4. Evaluates the model against the injected ground truth (`injected_source`)
     and saves the result to anomaly_evaluation.json.
  5. Saves the trained model so the API can score live readings with it.

Source identification: the sub-meter that deviates most from its OWN normal level
(z-score against the meter's median/std) is reported as the likely source. This is
a heuristic estimate, not a root-cause diagnosis.
"""
import argparse
import json

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from taqahsense_core import (
    ANOMALY_EVAL_FILE, ANOMALY_FILE, DATA_FILE, FEATURES, IF_MODEL_FILE,
    NO_CIRCUIT, NORMAL_RECOMMENDATION, RECOMMENDATIONS, SUB_METERS,
)


def fit_detector(df, contamination=0.03):
    """Train Isolation Forest and store per-meter baselines used for source attribution."""
    model = IsolationForest(contamination=contamination, random_state=42)
    model.fit(df[FEATURES])

    baselines = {}
    for col in SUB_METERS:
        std = float(df[col].std())
        baselines[col] = (float(df[col].median()), std if np.isfinite(std) and std > 0 else 1.0)

    return {"model": model, "baselines": baselines, "features": FEATURES, "contamination": contamination}


def score_dataframe(bundle, df):
    """Return (boolean anomaly flags, anomaly scores). Lower score = more abnormal."""
    X = df[bundle["features"]]
    flags = bundle["model"].predict(X) == -1
    scores = bundle["model"].decision_function(X)
    return flags, scores


def identify_source(row, baselines):
    """Sub-meter with the largest deviation from its own normal level."""
    z = {col: (row[col] - median) / std for col, (median, std) in baselines.items()}
    return max(z, key=z.get)


def apply_detection(df, bundle):
    """Return (updated dataframe, flags, scores) with the model's decisions applied."""
    flags, scores = score_dataframe(bundle, df)
    out = df.copy()

    # Keep the ground truth. Only derive it from anomaly_flag if the column is missing
    # (an old CSV that was never processed by the detector).
    if "injected_source" not in out.columns:
        out["injected_source"] = np.where(out.get("anomaly_flag", False), out.get("circuit", NO_CIRCUIT), NO_CIRCUIT)

    sources = np.full(len(out), NO_CIRCUIT, dtype=object)
    for i in np.flatnonzero(flags):
        sources[i] = identify_source(out.iloc[i], bundle["baselines"])

    out["anomaly_flag"] = flags
    out["is_anomaly"] = flags.astype(int)
    out["circuit"] = sources
    out["smart_recommendation"] = [RECOMMENDATIONS.get(s, NORMAL_RECOMMENDATION) for s in sources]
    return out, flags, scores


def evaluate(df, flags):
    """Compare the model with the injected anomalies. Returns None if no ground truth exists."""
    if "injected_source" not in df.columns:
        return None

    truth = (df["injected_source"].astype(str) != NO_CIRCUIT).to_numpy()
    tp = int((flags & truth).sum())
    fp = int((flags & ~truth).sum())
    fn = int((~flags & truth).sum())
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0

    # Event level: one injected event = one (day, source) group of injected rows
    ts = pd.to_datetime(df["timestamp"], errors="coerce")
    events = pd.DataFrame({"day": ts.dt.date, "src": df["injected_source"], "hit": flags})[truth]
    event_hits = events.groupby(["day", "src"])["hit"].any()

    # Source accuracy over correctly detected rows
    tp_mask = flags & truth
    source_acc = (
        float((df.loc[tp_mask, "circuit"] == df.loc[tp_mask, "injected_source"]).mean())
        if tp_mask.any() else None
    )

    return {
        "rows": int(len(df)),
        "injected_anomaly_rows": int(truth.sum()),
        "flagged_rows": int(flags.sum()),
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(f1, 3),
        "injected_events": int(len(event_hits)),
        "events_detected": int(event_hits.sum()),
        "source_identification_accuracy_on_tp": None if source_acc is None else round(source_acc, 3),
    }


def detect_anomalies_with_source(input_file=DATA_FILE, contamination=0.03):
    print("🤖 Running AI Anomaly Detection with Source Identification...")

    try:
        df = pd.read_csv(input_file)
    except FileNotFoundError:
        print("❌ Error: Cleaned data file not found. Please run clean_data.py first.")
        return

    bundle = fit_detector(df, contamination)
    updated, flags, scores = apply_detection(df, bundle)

    # 1) model decisions -> main data file (used by API + dashboard)
    updated.to_csv(input_file, index=False)

    # 2) report file with only the flagged rows
    if flags.any():
        report = updated.loc[flags].copy()
        report["anomaly_score"] = np.round(scores[flags], 4)
        report["anomaly_source"] = report["circuit"]
        report["anomaly"] = -1
        report_cols = (["timestamp", "global_active_power", "global_reactive_power", "voltage",
                        "global_intensity"] + SUB_METERS +
                       ["anomaly", "anomaly_score", "anomaly_source", "smart_recommendation"])
        report[report_cols].to_csv(ANOMALY_FILE, index=False)
        print(f"⚠️ Detected {int(flags.sum())} anomalous readings with identified sources!")
        print(f"✅ Results saved to '{ANOMALY_FILE}' and written back to '{input_file}'.")
    else:
        print("✨ No anomalies detected in the current window.")

    # 3) model for live scoring in the API
    joblib.dump(bundle, IF_MODEL_FILE)

    # 4) evaluation against the injected ground truth
    metrics = evaluate(updated, flags)
    if metrics:
        metrics["contamination"] = contamination
        with open(ANOMALY_EVAL_FILE, "w", encoding="utf-8") as f:
            json.dump(metrics, f, indent=2)
        print("📊 Evaluation vs injected anomalies:")
        for key, value in metrics.items():
            print(f"   {key}: {value}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Isolation Forest anomaly detection")
    parser.add_argument("--input", default=DATA_FILE)
    parser.add_argument("--contamination", type=float, default=0.03,
                        help="expected share of anomalous rows (default 0.03)")
    args = parser.parse_args()
    detect_anomalies_with_source(args.input, args.contamination)
