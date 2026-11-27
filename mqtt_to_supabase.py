"""
Subscribes to the smart-meter MQTT topic, VALIDATES every reading and stores the
valid ones in the Supabase `energy_readings` table. Invalid readings are rejected
and reported on the console instead of being written to the database.
"""
import json
import os

from supabase import Client, create_client

from taqahsense_core import get_mqtt_settings, make_mqtt_client, validate_reading

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
TABLE_NAME = "energy_readings"

if not SUPABASE_URL or not SUPABASE_KEY:
    raise SystemExit("SUPABASE_URL or SUPABASE_KEY is missing. Copy .env.example to .env and fill them in.")

settings = get_mqtt_settings()
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

stats = {"stored": 0, "rejected": 0}


def on_connect(client, userdata, flags, rc):
    if rc == 0:
        print(f"Successfully connected to MQTT Broker ({settings['broker']}, TLS: {settings['use_tls']})")
        client.subscribe(settings["topic"], qos=1)
        print(f"Subscribed to topic: {settings['topic']}")
    else:
        print(f"Failed to connect, return code: {rc}")


def on_message(client, userdata, msg):
    try:
        data = json.loads(msg.payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        stats["rejected"] += 1
        print(f"✖ Rejected: payload is not valid JSON ({e})")
        return

    is_valid, errors, cleaned = validate_reading(data)
    if not is_valid:
        stats["rejected"] += 1
        print(f"✖ Rejected reading ({'; '.join(errors)})")
        return

    try:
        supabase.table(TABLE_NAME).insert(cleaned).execute()
        stats["stored"] += 1
        print(f"✔ Stored reading {cleaned['timestamp']} "
              f"(stored: {stats['stored']}, rejected: {stats['rejected']})")
    except Exception as e:
        print(f"Error saving to Supabase: {e}")


client = make_mqtt_client(settings)
client.on_connect = on_connect
client.on_message = on_message

print("Connecting to MQTT Broker...")
client.connect(settings["broker"], settings["port"], 60)
client.loop_forever()
