"""
Uploads the commercial-building dataset to the Supabase `energy_readings` table
in batches. Only the columns of the table (UPLOAD_COLUMNS) are sent: the internal
columns used by the ML scripts (is_anomaly, smart_recommendation, injected_source)
are left out.
"""
import os

import pandas as pd
import requests

from taqahsense_core import DATA_FILE, UPLOAD_COLUMNS

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
TABLE_NAME = "energy_readings"
BATCH_SIZE = 500

if not SUPABASE_URL or not SUPABASE_KEY:
    print("❌ Error: SUPABASE_URL or SUPABASE_KEY is missing. Copy .env.example to .env and fill them in.")
    raise SystemExit(1)

if not os.path.exists(DATA_FILE):
    print(f"❌ Error: File '{DATA_FILE}' not found. Run clean_data.py first!")
    raise SystemExit(1)

df = pd.read_csv(DATA_FILE)
print(f"📦 Loaded {len(df)} records from {DATA_FILE}.")

missing = [c for c in UPLOAD_COLUMNS if c not in df.columns]
if missing:
    print(f"❌ Error: the dataset is missing columns {missing}. Re-run clean_data.py.")
    raise SystemExit(1)

df_to_upload = df[UPLOAD_COLUMNS].copy()
df_to_upload["anomaly_flag"] = df_to_upload["anomaly_flag"].astype(str).str.lower().isin(["true", "1"])
# JSON cannot hold NaN: send NULL instead
records = df_to_upload.astype(object).where(df_to_upload.notna(), None).to_dict(orient="records")

url = f"{SUPABASE_URL}/rest/v1/{TABLE_NAME}"
headers = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=minimal",
}

print("🚀 Uploading commercial facility data to Supabase...")
uploaded = 0
for start in range(0, len(records), BATCH_SIZE):
    batch = records[start:start + BATCH_SIZE]
    response = requests.post(url, json=batch, headers=headers, timeout=30)
    if response.status_code not in (200, 201):
        print(f"❌ Failed at batch starting at row {start}. Status: {response.status_code}")
        print(f"Response: {response.text}")
        print(f"   {uploaded} rows were uploaded before the failure.")
        raise SystemExit(1)
    uploaded += len(batch)
    print(f"   uploaded {uploaded}/{len(records)}")

print("✅ Success! Commercial building data uploaded to Supabase successfully.")
