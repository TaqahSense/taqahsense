"""
Shared configuration and helpers for the TaqahSense project.

Everything that used to be copy-pasted between scripts (column names, file
paths, recommendation texts, risk logic, MQTT settings) lives here so the
API, dashboard, ML scripts and MQTT scripts always agree with each other.
"""
import os

import numpy as np
import pandas as pd
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Load credentials from .env (next to this file, or in the working directory).
load_dotenv(os.path.join(BASE_DIR, ".env"))
load_dotenv()

# --------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------
DATA_FILE = os.path.join(BASE_DIR, "cleaned_commercial_building_power.csv")
FORECAST_FILE = os.path.join(BASE_DIR, "lstm_72h_forecast.csv")
ANOMALY_FILE = os.path.join(BASE_DIR, "detected_anomalies_with_sources.csv")
ANOMALY_EVAL_FILE = os.path.join(BASE_DIR, "anomaly_evaluation.json")
LSTM_METRICS_FILE = os.path.join(BASE_DIR, "lstm_metrics.json")
IF_MODEL_FILE = os.path.join(BASE_DIR, "isolation_forest_model.pkl")

# --------------------------------------------------------------------------
# Schema
# --------------------------------------------------------------------------
POWER_COLUMNS = ["global_active_power", "global_reactive_power", "voltage", "global_intensity"]
SUB_METERS = ["Kitchen & Cafeteria", "HVAC Systems", "Smart Lighting", "Server Room"]
FEATURES = ["global_active_power"] + SUB_METERS  # features used by Isolation Forest

# Columns that exist in the Supabase `energy_readings` table (same set the
# original upload script sent: everything except is_anomaly/smart_recommendation).
UPLOAD_COLUMNS = ["timestamp"] + POWER_COLUMNS + SUB_METERS + ["anomaly_flag", "circuit"]

NO_CIRCUIT = "Normal"  # NOTE: not "None" - pandas reads the text "None" back as NaN
NORMAL_RECOMMENDATION = "Normal Operation - Optimal Efficiency."

RECOMMENDATIONS = {
    "HVAC Systems": (
        "⚠️ HVAC Load Spike: Abnormal thermal surge during peak hours. "
        "Action: Inspect thermostat schedules and optimize compressor setpoints."
    ),
    "Server Room": (
        "🔥 Server Room Thermal Alert: High power draw and cooling strain detected. "
        "Action: Verify CRAC unit airflow, check rack load balancing, and clear ventilation paths."
    ),
    "Kitchen & Cafeteria": (
        "⚡ Kitchen Equipment Surge: Simultaneous heavy appliance usage detected. "
        "Action: Stagger commercial oven and dishwasher operating cycles to prevent phase imbalance."
    ),
    "Smart Lighting": (
        "💡 Lighting Load Deviation: Lighting demand is above its usual pattern. "
        "Action: Check occupancy-sensor and scheduling settings for zones left on out of hours."
    ),
}


# --------------------------------------------------------------------------
# Forecast risk (same rule used by lstm_model.py, the API and the dashboard)
# --------------------------------------------------------------------------
def risk_assessment(forecast_values, recent_values):
    """Compare the forecast peak with 135% of the recent 24h average load."""
    forecast_values = [float(v) for v in forecast_values]
    recent_values = [float(v) for v in recent_values]
    recent_avg = float(np.mean(recent_values)) if recent_values else 0.0
    threshold = recent_avg * 1.35 if recent_avg > 0 else 10.0
    peak = max(forecast_values) if forecast_values else 0.0

    if peak >= threshold:
        level = "HIGH RISK"
    elif peak >= threshold * 0.85:
        level = "MODERATE RISK"
    else:
        level = "LOW RISK"

    return {
        "risk_level": level,
        "peak_forecast_kw": round(peak, 2),
        "threshold_kw": round(threshold, 2),
        "recent_avg_kw": round(recent_avg, 2),
    }


# --------------------------------------------------------------------------
# Ingestion validation (used by mqtt_to_supabase.py)
# --------------------------------------------------------------------------
FIELD_LIMITS = {
    "global_active_power": (0.0, 50.0),
    "global_reactive_power": (0.0, 20.0),
    "voltage": (180.0, 260.0),
    "global_intensity": (0.0, 200.0),
    "Kitchen & Cafeteria": (0.0, 30.0),
    "HVAC Systems": (0.0, 30.0),
    "Smart Lighting": (0.0, 30.0),
    "Server Room": (0.0, 30.0),
}


def validate_reading(data):
    """
    Validate one smart-meter reading.

    Returns (is_valid, errors, cleaned). `cleaned` only contains known columns,
    with numeric values converted to float, so unknown fields never reach the DB.
    """
    if not isinstance(data, dict):
        return False, ["payload is not a JSON object"], None

    errors, cleaned = [], {}

    ts = pd.to_datetime(data.get("timestamp"), errors="coerce")
    if pd.isna(ts):
        errors.append("timestamp: missing or invalid")
    else:
        cleaned["timestamp"] = ts.strftime("%Y-%m-%d %H:%M:%S")

    for col, (lo, hi) in FIELD_LIMITS.items():
        try:
            value = float(data.get(col))
        except (TypeError, ValueError):
            errors.append(f"{col}: missing or non-numeric")
            continue
        if not np.isfinite(value) or not (lo <= value <= hi):
            errors.append(f"{col}: value {value} outside allowed range [{lo}, {hi}]")
            continue
        cleaned[col] = value

    if "anomaly_flag" in data:
        flag = data["anomaly_flag"]
        if isinstance(flag, str):
            flag = flag.strip().lower() in ("true", "1")
        cleaned["anomaly_flag"] = bool(flag)
    if isinstance(data.get("circuit"), str):
        cleaned["circuit"] = data["circuit"]

    return (not errors), errors, cleaned


# --------------------------------------------------------------------------
# MQTT
# --------------------------------------------------------------------------
def get_mqtt_settings():
    """
    Read MQTT settings from the environment.
    TLS is switched on automatically for port 8883, or explicitly with MQTT_TLS=true.
    """
    port = int(os.getenv("MQTT_PORT", "1883"))
    tls_env = os.getenv("MQTT_TLS")
    use_tls = (tls_env.strip().lower() in ("1", "true", "yes")) if tls_env else (port == 8883)
    return {
        "broker": os.getenv("MQTT_BROKER", "broker.hivemq.com"),
        "port": port,
        "topic": os.getenv("MQTT_TOPIC", "taqahsense/smart_meter/data"),
        "use_tls": use_tls,
        "username": os.getenv("MQTT_USERNAME"),
        "password": os.getenv("MQTT_PASSWORD"),
    }


def make_mqtt_client(settings):
    """Create a paho client that works with both paho-mqtt 1.x and 2.x."""
    import paho.mqtt.client as mqtt

    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)  # paho-mqtt >= 2.0
    except AttributeError:
        client = mqtt.Client()  # paho-mqtt 1.x

    if settings["use_tls"]:
        client.tls_set()
    if settings["username"]:
        client.username_pw_set(settings["username"], settings["password"])
    return client
