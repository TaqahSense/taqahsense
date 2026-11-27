import datetime
import os
import time

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

from taqahsense_core import (
    DATA_FILE, FORECAST_FILE, RECOMMENDATIONS, SUB_METERS, risk_assessment,
)

# ---------------------------------------------------------------------------
# Page setup
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="TaqahSense Smart Building Energy Dashboard",
    page_icon="⚡",
    layout="wide"
)

st.markdown("""
    <style>
    .main { background-color: #f4f6f9; }
    .stMetric { background-color: #ffffff; padding: 15px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.02); }
    </style>
""", unsafe_allow_html=True)

st.title("⚡ TaqahSense - AI-Powered Smart Building Energy & Decision Support System")
st.markdown("---")

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")
API_KEY = os.getenv("TAQAHSENSE_API_KEY")
STREAM_INTERVAL_SECONDS = 1.5

if not API_KEY:
    st.error("TAQAHSENSE_API_KEY is not set. Copy .env.example to .env and set the same key used by the API.")
    st.stop()

HEADERS = {"X-API-Key": API_KEY}

# Unit and aggregation per metric. Readings are hourly averages, so summing kW over
# hours gives kWh; voltage and current are averaged instead of summed.
METRIC_INFO = {
    "global_active_power": ("Total Energy", "kWh", "sum"),
    "global_reactive_power": ("Total Reactive Energy", "kVArh", "sum"),
    "voltage": ("Average Voltage", "V", "mean"),
    "global_intensity": ("Average Current", "A", "mean"),
    **{meter: (f"{meter} Energy", "kWh", "sum") for meter in SUB_METERS},
}

# ---------------------------------------------------------------------------
# Sidebar: live stream controls (the actual streaming step runs at the END of the
# script, after the whole dashboard has been drawn)
# ---------------------------------------------------------------------------
st.sidebar.markdown("### 🎛️ AI Real-Time Streaming")

if "streaming" not in st.session_state:
    st.session_state.streaming = False
if "last_reading" not in st.session_state:
    st.session_state.last_reading = None

col_start, col_stop = st.sidebar.columns(2)
with col_start:
    if st.button("▶️ Start Live Stream"):
        st.session_state.streaming = True
with col_stop:
    if st.button("⏹️ Stop Stream"):
        st.session_state.streaming = False

inject_anomaly = st.sidebar.checkbox("Inject a simulated surge in streamed readings", value=False)

stream_placeholder = st.empty()
if st.session_state.streaming:
    last = st.session_state.last_reading
    if last:
        reading = last.get("latest_reading", {})
        verdict = f"⚠️ ANOMALY in {reading.get('circuit')}" if last.get("is_anomaly") else "normal"
        stream_placeholder.info(
            f"⚡ Live stream active. Latest reading {reading.get('timestamp')}: "
            f"{reading.get('global_active_power')} kW - {verdict}"
        )
    else:
        stream_placeholder.info("⚡ Live stream active. Waiting for the first reading...")
else:
    stream_placeholder.success("🟢 System ready. Click 'Start Live Stream' to demonstrate real-time ingestion.")

if st.sidebar.button("🔄 Refresh Dashboard Data"):
    st.rerun()

# ---------------------------------------------------------------------------
# Load data (API first, local CSV as a fallback)
# ---------------------------------------------------------------------------
df_readings = pd.DataFrame()
df_anomalies = pd.DataFrame()
data_source = "API"

try:
    r1 = requests.get(f"{API_URL}/readings", headers=HEADERS, timeout=5)
    r2 = requests.get(f"{API_URL}/anomalies", headers=HEADERS, timeout=5)
    r1.raise_for_status()
    r2.raise_for_status()
    df_readings = pd.DataFrame(r1.json())
    df_anomalies = pd.DataFrame(r2.json())
except Exception:
    data_source = "local CSV (API unreachable)"
    try:
        df_readings = pd.read_csv(DATA_FILE)
        if "anomaly_flag" in df_readings.columns:
            df_readings["anomaly_flag"] = df_readings["anomaly_flag"].astype(str).str.lower().isin(["true", "1", "1.0"])
            df_anomalies = df_readings[df_readings["anomaly_flag"]].copy()
    except Exception as e:
        st.error(f"Data Load Error: {e}")
        st.stop()

st.sidebar.caption(f"Data source: {data_source}")


def add_date_columns(frame):
    if not frame.empty and "timestamp" in frame.columns:
        frame["dt_parsed"] = pd.to_datetime(frame["timestamp"], errors="coerce")
        frame = frame.dropna(subset=["dt_parsed"]).copy()
        frame["date_str"] = frame["dt_parsed"].dt.strftime("%Y-%m-%d")
    return frame


df_readings = add_date_columns(df_readings)
df_anomalies = add_date_columns(df_anomalies)

# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------
st.sidebar.markdown("---")
st.sidebar.subheader("🔍 Advanced Filters")

available_metrics = [m for m in METRIC_INFO if not df_readings.empty and m in df_readings.columns]
selected_metric = st.sidebar.selectbox(
    "Select Power Metric / Circuit:",
    available_metrics if available_metrics else ["global_active_power"]
)

if not df_readings.empty and "date_str" in df_readings.columns:
    all_dates = sorted(df_readings["date_str"].unique())
    min_date = pd.to_datetime(all_dates[0]).date()
    max_date = max(pd.to_datetime(all_dates[-1]).date(), datetime.date.today())
    date_range = st.sidebar.date_input("Filter by Date Range:", value=(min_date, max_date))

    if isinstance(date_range, tuple) and len(date_range) == 2:
        start_d, end_d = date_range
    else:
        start_d = end_d = date_range[0] if isinstance(date_range, tuple) else date_range

    start_str = start_d.strftime('%Y-%m-%d')
    end_str = end_d.strftime('%Y-%m-%d')

    mask = (df_readings["date_str"] >= start_str) & (df_readings["date_str"] <= end_str)
    filtered_df = df_readings.loc[mask]
else:
    filtered_df = df_readings
    start_str = end_str = None

if not df_anomalies.empty and "date_str" in df_anomalies.columns and start_str and end_str:
    mask_anomalies = (df_anomalies["date_str"] >= start_str) & (df_anomalies["date_str"] <= end_str)
    filtered_anomalies = df_anomalies.loc[mask_anomalies]

    # the anomaly table follows the selected circuit
    if selected_metric in SUB_METERS and "circuit" in filtered_anomalies.columns:
        filtered_anomalies = filtered_anomalies[filtered_anomalies["circuit"] == selected_metric]
else:
    filtered_anomalies = df_anomalies
anomaly_count = len(filtered_anomalies)

# ---------------------------------------------------------------------------
# KPI row
# ---------------------------------------------------------------------------
metric_label, metric_unit, metric_agg = METRIC_INFO.get(selected_metric, ("Total Energy", "kWh", "sum"))

col1, col2, col3, col4 = st.columns(4)
with col1:
    st.metric("📊 Filtered Readings", len(filtered_df))
with col2:
    st.metric("⚠️ Detected Anomalies", anomaly_count,
              delta=f"-{anomaly_count}" if anomaly_count > 0 else "Stable", delta_color="inverse")
with col3:
    if not filtered_df.empty and selected_metric in filtered_df.columns:
        value = filtered_df[selected_metric].sum() if metric_agg == "sum" else filtered_df[selected_metric].mean()
    else:
        value = 0
    st.metric(f"⚡ {metric_label}", f"{round(value, 2)} {metric_unit}")
with col4:
    status_bg = "#d4edda" if anomaly_count == 0 else "#f8d7da"
    status_color = "#155724" if anomaly_count == 0 else "#721c24"
    status_msg = "Stable 🟢" if anomaly_count == 0 else "Attention Required ⚠️"
    st.markdown(f"""
        <div style="background-color: #ffffff; padding: 11px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.02); border: 1px solid #e0e0e0;">
            <p style="font-size: 14px; color: #6c757d; margin-bottom: 4px;">🏗️ Building Status</p>
            <p style="font-size: 15px; font-weight: bold; color: {status_color}; background-color: {status_bg}; padding: 4px 8px; border-radius: 4px; display: inline-block; margin: 0;">{status_msg}</p>
        </div>
    """, unsafe_allow_html=True)

st.markdown("---")

# ---------------------------------------------------------------------------
# Recommendations: taken from the detected anomalies themselves
# ---------------------------------------------------------------------------
st.subheader("💡 AI-Driven Actionable Recommendations & Decision Support")

if anomaly_count > 0:
    st.warning(f"⚠️ {anomaly_count} anomalous readings detected in the selected date range ({start_str} to {end_str}).")

    if "circuit" in filtered_anomalies.columns:
        per_circuit = filtered_anomalies["circuit"].value_counts()
        for circuit, count in per_circuit.items():
            text = None
            if "smart_recommendation" in filtered_anomalies.columns:
                modes = filtered_anomalies.loc[filtered_anomalies["circuit"] == circuit, "smart_recommendation"].mode()
                text = modes.iloc[0] if len(modes) else None
            text = text or RECOMMENDATIONS.get(
                circuit, "Unusual power deviation recorded. Verify equipment schedules and load distribution."
            )
            st.markdown(f"* **{circuit}** ({count} readings): {text}")
    else:
        st.markdown("* Unusual power deviation recorded. Verify equipment schedules and load distribution.")
else:
    st.success("✅ All commercial facility circuits and sub-metering zones are operating within normal thresholds.")
st.markdown("---")

# ---------------------------------------------------------------------------
# Timeline with anomaly overlay
# ---------------------------------------------------------------------------
st.subheader("📈 Timeline Analysis & Facility Monitoring (with Anomaly Overlay)")

if not filtered_df.empty and selected_metric in filtered_df.columns:
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=filtered_df["dt_parsed"],
        y=filtered_df[selected_metric],
        mode='lines',
        name=f'{selected_metric} Trend',
        line=dict(color='#1f77b4', width=2)
    ))

    if not filtered_anomalies.empty and selected_metric in filtered_anomalies.columns:
        fig.add_trace(go.Scatter(
            x=filtered_anomalies["dt_parsed"],
            y=filtered_anomalies[selected_metric],
            mode='markers',
            name='Detected Anomalies',
            marker=dict(color='red', size=11, symbol='circle', line=dict(width=1, color='darkred'))
        ))

    fig.update_layout(
        title=f"Timeline of {selected_metric} with Highlighted Anomalies",
        xaxis_title="Timestamp",
        yaxis_title=selected_metric,
        template="plotly_white",
        hovermode="x unified",
        margin=dict(l=10, r=10, t=40, b=10)
    )
    st.plotly_chart(fig, use_container_width=True)
else:
    st.info("No data available for the selected metric and date range.")

st.markdown("---")

# ---------------------------------------------------------------------------
# Sub-metering overview
# ---------------------------------------------------------------------------
st.subheader("🏢 Sub-Metering Energy Overview")
available_sub_meters = [m for m in SUB_METERS if not filtered_df.empty and m in filtered_df.columns]

if available_sub_meters:
    sub_cols = st.columns(len(available_sub_meters))
    for i, sm in enumerate(available_sub_meters):
        with sub_cols[i]:
            st.metric(f"{sm} (Total)", f"{round(filtered_df[sm].sum(), 2)} kWh")
else:
    st.info("No sub-metering breakdown available.")

st.markdown("---")

# ---------------------------------------------------------------------------
# Anomaly table
# ---------------------------------------------------------------------------
st.subheader("⚠️ Detected Anomalies with Sources & Timestamp")
if not filtered_anomalies.empty:
    table_cols = [c for c in ["timestamp", "circuit", "global_active_power"] + SUB_METERS + ["smart_recommendation"]
                  if c in filtered_anomalies.columns]
    st.dataframe(filtered_anomalies[table_cols], use_container_width=True)
else:
    st.success("✅ No anomalies detected for the selected date range. Facility is operating normally.")

st.markdown("---")

# ---------------------------------------------------------------------------
# 72-hour forecast. The LSTM forecasts the building's TOTAL active power, so this
# section is independent of the metric chosen in the sidebar.
# ---------------------------------------------------------------------------
st.subheader("📈 72-Hour Total Load Forecast (LSTM) & Risk Indicator")
st.caption("The forecast covers total building load (global_active_power) and does not change with the selected metric.")

total_col = "global_active_power"
if not df_readings.empty and total_col in df_readings.columns:
    horizon = 72
    forecast_vals, future_dates, source_label = [], None, None

    # 1) API  2) local forecast file  3) simple trend estimate
    try:
        resp = requests.get(f"{API_URL}/forecast", headers=HEADERS, timeout=5)
        resp.raise_for_status()
        payload = resp.json()
        fc_df = pd.DataFrame(payload["forecast"]).head(horizon)
        forecast_vals = [round(float(v), 2) for v in fc_df["forecast_global_active_power"]]
        future_dates = pd.to_datetime(fc_df["timestamp"], errors="coerce")
        source_label = "LSTM model output via API (`/forecast`)"
    except Exception:
        try:
            fc_df = pd.read_csv(FORECAST_FILE).head(horizon)
            forecast_vals = [round(float(v), 2) for v in fc_df["forecast_global_active_power"]]
            future_dates = pd.to_datetime(fc_df["timestamp"], errors="coerce")
            source_label = "LSTM model output (`lstm_72h_forecast.csv`)"
        except Exception:
            forecast_vals = []

    if not forecast_vals or (future_dates is not None and future_dates.isna().any()):
        series_data = df_readings[total_col].dropna().reset_index(drop=True)
        if len(series_data) >= 24:
            baseline = float(series_data.iloc[-24:].mean())
            trend = (float(series_data.iloc[-1]) - float(series_data.iloc[-24])) / 23.0
        else:
            baseline = float(series_data.mean()) if len(series_data) > 0 else 0.0
            trend = 0.0
        forecast_vals = [
            round(max(0.1, baseline + trend * step * 0.15 + 0.12 * baseline * np.sin(2 * np.pi * step / 24.0)), 2)
            for step in range(1, horizon + 1)
        ]
        future_dates = None
        source_label = "Fallback Trend Estimate (LSTM forecast not available)"

    if future_dates is None or len(future_dates) != len(forecast_vals):
        last_ts = df_readings["dt_parsed"].iloc[-1]
        future_dates = pd.date_range(start=last_ts + pd.Timedelta(hours=1), periods=len(forecast_vals), freq="h")

    risk = risk_assessment(forecast_vals, df_readings[total_col].dropna().tail(24).tolist())
    st.caption(f"Forecast Source: {source_label}")

    peak, threshold = risk["peak_forecast_kw"], risk["threshold_kw"]
    if risk["risk_level"] == "HIGH RISK":
        st.error(f"🔴 High Forecast Risk: Peak predicted load reaches {peak} kW over the next 72 hours (Threshold: {threshold} kW).")
    elif risk["risk_level"] == "MODERATE RISK":
        st.warning(f"🟡 Moderate Forecast Risk: Predicted peak up to {peak} kW over the next 72 hours (Threshold: {threshold} kW).")
    else:
        st.success(f"🟢 Low Forecast Risk: Predicted load remains within safe limits (Max: {peak} kW).")

    fig_fc = go.Figure()
    fig_fc.add_trace(go.Scatter(
        x=future_dates, y=forecast_vals, mode="lines", name="72h LSTM Forecast",
        line=dict(color="#ff7f0e", width=2.5, dash="dot")
    ))
    fig_fc.update_layout(
        title="Next 72 Hours Forecast (Total Active Power)",
        xaxis_title="Future Timestamp",
        yaxis_title="Power (kW)",
        template="plotly_white",
        margin=dict(l=10, r=10, t=40, b=10)
    )
    st.plotly_chart(fig_fc, use_container_width=True)
else:
    st.info("No data available for the forecast.")

# ---------------------------------------------------------------------------
# Live stream step. It runs LAST so the full dashboard is drawn before each rerun.
# ---------------------------------------------------------------------------
if st.session_state.streaming:
    ingested = False
    try:
        res = requests.post(
            f"{API_URL}/run-anomaly-scan",
            headers=HEADERS,
            params={"inject": str(inject_anomaly).lower()},
            timeout=10,
        )
        if res.status_code == 200:
            st.session_state.last_reading = res.json()
            ingested = True
        else:
            st.session_state.streaming = False
            st.warning(f"⚠️ Stream paused: server returned {res.status_code} - {res.text[:200]}")
    except Exception as e:
        st.session_state.streaming = False
        st.error(f"❌ Stream disconnected: {e}")

    if ingested:
        time.sleep(STREAM_INTERVAL_SECONDS)
        st.rerun()  # outside the try block on purpose
