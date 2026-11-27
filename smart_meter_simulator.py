"""
Console smart-meter simulator: prints one reading per interval from the commercial-
building dataset, as a smart meter would report it. (It only prints; use
mqtt_to_supabase.py to actually send the readings to the MQTT broker.)
"""
import argparse
import json
import time

import pandas as pd

from taqahsense_core import DATA_FILE, SUB_METERS


def main():
    parser = argparse.ArgumentParser(description="TaqahSense smart meter simulator")
    parser.add_argument("--interval", type=float, default=1.0, help="seconds between readings")
    parser.add_argument("--limit", type=int, default=None, help="print only the first N readings")
    args = parser.parse_args()

    df = pd.read_csv(DATA_FILE)
    if args.limit:
        df = df.head(args.limit)

    print("Smart Meter Simulator Started...")
    print("--------------------------------")

    for _, row in df.iterrows():
        reading = {
            "timestamp": str(row["timestamp"]),
            "active_power_kw": float(row["global_active_power"]),
            "reactive_power_kvar": float(row["global_reactive_power"]),
            "voltage_v": float(row["voltage"]),
            "current_a": float(row["global_intensity"]),
            "sub_meters_kw": {meter: float(row[meter]) for meter in SUB_METERS},
        }
        print(json.dumps(reading, indent=2))
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
