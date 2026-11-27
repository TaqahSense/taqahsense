"""
LSTM forecasting of the building's total active power (72 hours ahead).

Univariate model: it uses only `global_active_power` (last 24 hours -> next hour),
then forecasts 72 hours recursively. Besides the forecast it now saves lstm_metrics.json
with the test-set error (RMSE / MAE) and two naive baselines, so the model's accuracy
can be reported and compared instead of only printed to the console.
"""
import json
import os
import random
from datetime import datetime

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.preprocessing import MinMaxScaler
import tensorflow as tf
from tensorflow.keras.layers import LSTM, Dense, Dropout
from tensorflow.keras.models import Sequential

from taqahsense_core import BASE_DIR, DATA_FILE, FORECAST_FILE, LSTM_METRICS_FILE, risk_assessment

SEED = 42
random.seed(SEED)
np.random.seed(SEED)
tf.random.set_seed(SEED)

LOOKBACK = 24     # hours of history used for each prediction
HORIZON = 72      # hours to forecast
EPOCHS = 15
BATCH_SIZE = 32

# 1. Load the commercial building dataset
print("Loading cleaned commercial dataset...")
df = pd.read_csv(DATA_FILE)

# 2. Prepare the time index and aggregate readings hourly
df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
df = df.dropna(subset=["timestamp"]).sort_values("timestamp")
df = df.set_index("timestamp")

hourly_df = df[["global_active_power"]].resample("1h").mean().dropna()

# 3. Scale to [0, 1]
scaler = MinMaxScaler(feature_range=(0, 1))
scaled_data = scaler.fit_transform(hourly_df)

# 4. Build sequences (last 24 hours -> next hour)
X, y = [], []
for i in range(LOOKBACK, len(scaled_data)):
    X.append(scaled_data[i - LOOKBACK:i, 0])
    y.append(scaled_data[i, 0])

X, y = np.array(X), np.array(y)
X = np.reshape(X, (X.shape[0], X.shape[1], 1))

# 5. Chronological train / test split
split_idx = max(1, int(len(X) * 0.8)) if len(X) > 25 else max(1, len(X) - 1)
X_train, X_test = X[:split_idx], X[split_idx:]
y_train, y_test = y[:split_idx], y[split_idx:]

# 6. Build the LSTM model
print("Building LSTM Model Architecture...")
model = Sequential([
    LSTM(units=50, return_sequences=True, input_shape=(X_train.shape[1], 1)),
    Dropout(0.2),
    LSTM(units=50, return_sequences=False),
    Dropout(0.2),
    Dense(units=1)
])

model.compile(optimizer="adam", loss="mean_squared_error")

# 7. Train
print("Training LSTM model...")
model.fit(X_train, y_train, epochs=EPOCHS, batch_size=BATCH_SIZE, validation_split=0.1, verbose=0)

# 8. Evaluate on the test set and compare with two naive baselines
metrics = {
    "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    "target": "global_active_power (kW)",
    "lookback_hours": LOOKBACK,
    "epochs": EPOCHS,
    "train_samples": int(len(X_train)),
    "test_samples": int(len(X_test)),
}

if len(X_test) > 0:
    predictions = model.predict(X_test, verbose=0)
    predictions_actual = scaler.inverse_transform(predictions)
    y_test_actual = scaler.inverse_transform(y_test.reshape(-1, 1))

    rmse = float(np.sqrt(mean_squared_error(y_test_actual, predictions_actual)))
    mae = float(mean_absolute_error(y_test_actual, predictions_actual))

    # Baseline 1 (persistence): next hour = last observed hour
    persistence = scaler.inverse_transform(X_test[:, -1, :])
    # Baseline 2 (seasonal naive): next hour = same hour yesterday
    seasonal = scaler.inverse_transform(X_test[:, 0, :])

    metrics.update({
        "rmse_kw": round(rmse, 4),
        "mae_kw": round(mae, 4),
        "baseline_persistence_rmse_kw": round(float(np.sqrt(mean_squared_error(y_test_actual, persistence))), 4),
        "baseline_seasonal_naive_rmse_kw": round(float(np.sqrt(mean_squared_error(y_test_actual, seasonal))), 4),
    })

    print("-" * 45)
    print("LSTM Model Evaluation Completed!")
    print(f"RMSE: {rmse:.4f} kW | MAE: {mae:.4f} kW")
    print(f"Baselines RMSE -> persistence: {metrics['baseline_persistence_rmse_kw']} kW, "
          f"seasonal-naive (24h): {metrics['baseline_seasonal_naive_rmse_kw']} kW")
    print("-" * 45)
else:
    print("Not enough data for a test set; skipping evaluation.")

# 9. Recursive 72-hour forecast
last_window = scaled_data[-LOOKBACK:].reshape(1, LOOKBACK, 1).copy()
future_scaled = []

for _ in range(HORIZON):
    next_pred = model.predict(last_window, verbose=0)[0, 0]
    future_scaled.append(next_pred)
    last_window = np.append(last_window[:, 1:, :], [[[next_pred]]], axis=1)

future_forecast = scaler.inverse_transform(np.array(future_scaled).reshape(-1, 1)).flatten()
last_ts = hourly_df.index[-1]
future_index = pd.date_range(start=last_ts + pd.Timedelta(hours=1), periods=HORIZON, freq="h")

forecast_df = pd.DataFrame({
    "timestamp": future_index,
    "forecast_global_active_power": np.round(future_forecast, 2)
})

risk = risk_assessment(
    forecast_df["forecast_global_active_power"].tolist(),
    hourly_df["global_active_power"].tail(24).tolist(),
)
metrics.update(risk)

print(f"72-Hour Forecast Peak: {risk['peak_forecast_kw']:.2f} kW | Risk Indicator: {risk['risk_level']}")
forecast_df.to_csv(FORECAST_FILE, index=False)

# 10. Save model, scaler and metrics
model.save(os.path.join(BASE_DIR, "lstm_power_forecasting_model.h5"))
joblib.dump(scaler, os.path.join(BASE_DIR, "lstm_scaler.pkl"))
with open(LSTM_METRICS_FILE, "w", encoding="utf-8") as f:
    json.dump(metrics, f, indent=2)
print("Saved: lstm_power_forecasting_model.h5, lstm_scaler.pkl, lstm_72h_forecast.csv, lstm_metrics.json")
