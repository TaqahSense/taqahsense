# ⚡ TaqahSense: Smart Building Energy Monitoring & Anomaly Detection

TaqahSense is a smart-building energy platform prototype for commercial facilities. It
monitors electricity consumption (total load and four sub-meters), detects anomalous
consumption with machine learning, forecasts the next 72 hours of load, and shows
everything with actionable recommendations in an interactive dashboard.

> **Note on data:** the dataset is **simulated** (`clean_data.py`, fixed random seed). It
> imitates the daily load pattern of Building Data Genome style commercial buildings for
> October 2026 and contains three deliberately injected anomalies. It is not real meter data.

---

## 🏗️ What is implemented

| Layer | Implementation | Files |
|---|---|---|
| Data simulation | Hourly commercial-building data, 4 sub-meters, injected anomalies as ground truth | `clean_data.py` |
| Anomaly detection | Isolation Forest (batch) + source identification (sub-meter with the largest deviation from its own normal level). Evaluated against the injected anomalies | `anomaly_detector.py` → `anomaly_evaluation.json` |
| Forecasting | Univariate LSTM (24 h history → next hour), 72-hour recursive forecast, risk indicator, RMSE/MAE and naive baselines | `lstm_model.py` → `lstm_metrics.json` |
| Backend API | FastAPI, API-key authentication on every data endpoint, live-reading simulation scored by the trained model | `api.py` |
| Dashboard | Streamlit + Plotly: KPIs, filters, anomaly overlay, recommendations, sub-meter totals, 72 h forecast, live stream demo | `dashboard.py` |
| Cloud storage | Supabase (PostgreSQL) table `energy_readings`; loaded by script or through MQTT | `upload_to_supabase.py`, `mqtt_to_supabase.py` |
| IoT messaging | MQTT publisher / subscriber with payload validation, optional TLS | `mqtt_publisher.py`, `mqtt_to_supabase.py` |
| Shared code | Columns, paths, recommendations, risk rule, validation, MQTT settings | `taqahsense_core.py` |

### Data flow

```
clean_data.py ─► cleaned_commercial_building_power.csv ─► anomaly_detector.py (Isolation Forest)
                          │                                   writes decisions back + model file
                          ├─► lstm_model.py ─► lstm_72h_forecast.csv
                          ▼
                   api.py (FastAPI) ─► dashboard.py (Streamlit)

mqtt_publisher.py ─► MQTT broker ─► mqtt_to_supabase.py (validates) ─► Supabase `energy_readings`
upload_to_supabase.py ───────────────────────────────────────────────► Supabase `energy_readings`
```

The dashboard reads its data through the API (which reads the local CSV file). Supabase is
a storage target in this prototype: the dashboard does not read from it.

---

## 🛠️ Tech stack
* **Backend & API:** Python, FastAPI, Uvicorn, Pandas, NumPy
* **Machine learning:** Scikit-Learn (Isolation Forest), TensorFlow/Keras (LSTM)
* **Dashboard:** Streamlit, Plotly
* **Database & messaging:** Supabase (PostgreSQL), MQTT (paho-mqtt, HiveMQ public broker)

---

## 🚀 Installation & run guide

```bash
git clone <your-repository-url>
cd TaqahSense
pip install -r requirements.txt
```

**1. Configure** – copy `.env.example` to `.env` and fill it in (the code reads `.env`).
Set `TAQAHSENSE_API_KEY` to your own long random secret. The API will not start without it.

**2. Build the data and the models** (in this order):
```bash
python clean_data.py          # simulated dataset
python anomaly_detector.py    # Isolation Forest + evaluation (anomaly_evaluation.json)
python lstm_model.py          # LSTM forecast + metrics (lstm_metrics.json)
```

**3. Start the system** (two terminals):
```bash
uvicorn api:app --reload
streamlit run dashboard.py
```
In the dashboard, *Start Live Stream* adds one simulated hourly reading per step, scored by
the Isolation Forest. Tick *Inject a simulated surge* to demonstrate a live detection.
Each streamed reading is appended to the CSV file; re-run `clean_data.py` and
`anomaly_detector.py` to reset the demo data.

**4. Optional – cloud storage and MQTT:**
```bash
python upload_to_supabase.py   # one-off upload of the dataset
python mqtt_to_supabase.py     # terminal A: subscribe, validate, store
python mqtt_publisher.py       # terminal B: publish readings
```
The Supabase table `energy_readings` must contain these columns: `timestamp`, `global_active_power`,
`global_reactive_power`, `voltage`, `global_intensity`, `Kitchen & Cafeteria`, `HVAC Systems`,
`Smart Lighting`, `Server Room`, `anomaly_flag`, `circuit`.

---

## ⚠️ Known limitations (prototype scope)

* Data is simulated; accuracy figures describe the simulation, not a real building.
* Anomaly detection runs in batch; the live stream scores readings with the saved model but there is no continuous retraining.
* "Source" of an anomaly is a heuristic estimate (largest deviation per sub-meter), not a root-cause diagnosis.
* The LSTM is univariate (total active power only) and is not served by an inference endpoint: the API serves the forecast file produced by `lstm_model.py`.
* Access control is a single shared API key. There is no user login and no role-based access.
* The public HiveMQ broker is open to everyone: use TLS (`MQTT_PORT=8883`) and, for anything beyond a demo, a private broker with authentication.
* API and dashboard run locally; only Supabase and the MQTT broker are cloud services.

---

## 👥 Project Team (Jubail Industrial College)
Lolwah Alsubaie · Amjad Alsaud · Sara Alsubaie · Lujain Alfadhel
