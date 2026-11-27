"""
Generates the SIMULATED commercial-building dataset used by TaqahSense.

The data is synthetic (numpy, fixed seed) and imitates the daily load pattern of
Building Data Genome (BDG) style commercial buildings. It is not real meter data.

Three anomalies are injected on purpose (days 10, 20, 30). They are stored in the
`injected_source` column as ground truth, so the Isolation Forest in
anomaly_detector.py can be evaluated against them. Until the detector is run,
`anomaly_flag` simply mirrors these injected labels.
"""
import numpy as np
import pandas as pd
from datetime import datetime

from taqahsense_core import DATA_FILE, NO_CIRCUIT, NORMAL_RECOMMENDATION, RECOMMENDATIONS


def generate_bdg_october_data():
    print("⚡ Generating BDG-simulated October time-series data for TaqahSense...")

    # Full month of October 2026, hourly resolution
    start_date = datetime(2026, 10, 1, 0, 0, 0)
    end_date = datetime(2026, 10, 31, 23, 59, 59)

    timestamps = pd.date_range(start=start_date, end=end_date, freq='h')
    n = len(timestamps)

    np.random.seed(42)

    # Commercial-building load behaviour: daily sinusoid reflecting working hours / peak
    daily_cycle = np.sin(np.linspace(0, n * 2 * np.pi / 24, n))
    base_load = 3.0 + 1.2 * np.maximum(0, daily_cycle)

    df = pd.DataFrame()
    df["timestamp"] = timestamps

    # Main metrics
    df["global_active_power"] = np.clip(base_load + np.random.normal(0, 0.3, n), 1.5, 6.0)
    df["global_reactive_power"] = np.random.uniform(0.15, 0.45, n)
    df["voltage"] = np.random.normal(232.0, 1.5, n)
    df["global_intensity"] = df["global_active_power"] * 4.2

    # Sub-metering loads
    df["Kitchen & Cafeteria"] = np.clip(0.8 + 0.5 * np.maximum(0, daily_cycle) + np.random.normal(0, 0.1, n), 0.5, 2.5)
    df["HVAC Systems"] = np.clip(2.0 + 1.8 * np.maximum(0, daily_cycle) + np.random.normal(0, 0.2, n), 1.0, 5.5)
    df["Smart Lighting"] = np.clip(0.4 + 0.2 * np.abs(daily_cycle) + np.random.normal(0, 0.05, n), 0.2, 1.0)
    df["Server Room"] = np.random.uniform(1.5, 2.2, n)  # stable server load

    # Default state: normal operation
    df["anomaly_flag"] = False
    df["is_anomaly"] = 0
    df["circuit"] = NO_CIRCUIT
    df["smart_recommendation"] = NORMAL_RECOMMENDATION
    df["injected_source"] = NO_CIRCUIT  # ground truth for evaluating the ML detector

    def inject(mask, column, low, high, circuit):
        count = mask.sum()
        if count > 0:
            df.loc[mask, column] = np.random.uniform(low, high, count)
            df.loc[mask, "anomaly_flag"] = True
            df.loc[mask, "is_anomaly"] = 1
            df.loc[mask, "circuit"] = circuit
            df.loc[mask, "injected_source"] = circuit
            df.loc[mask, "smart_recommendation"] = RECOMMENDATIONS[circuit]

    day, hour = df["timestamp"].dt.day, df["timestamp"].dt.hour
    # Day 10: HVAC surge | Day 20: Server Room surge | Day 30: Kitchen surge
    inject((day == 10) & hour.isin([14, 15, 16]), "HVAC Systems", 8.5, 9.8, "HVAC Systems")
    inject((day == 20) & hour.isin([12, 13, 14]), "Server Room", 7.5, 9.2, "Server Room")
    inject((day == 30) & hour.isin([11, 12, 13]), "Kitchen & Cafeteria", 6.5, 8.5, "Kitchen & Cafeteria")

    df = df.ffill()
    df = df.fillna(value=0.5)

    # global_active_power = sum of the four sub-meters
    sub_cols = ["HVAC Systems", "Server Room", "Kitchen & Cafeteria", "Smart Lighting"]
    df["global_active_power"] = df[sub_cols].sum(axis=1).round(2)

    df.to_csv(DATA_FILE, index=False)
    print(f"✅ BDG-mimicked October dataset generated successfully ({n} records) -> {DATA_FILE}")


if __name__ == '__main__':
    generate_bdg_october_data()
