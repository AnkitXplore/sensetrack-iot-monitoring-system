"""Send clearly labelled synthetic readings to a local SenseTrack instance."""

import argparse
import os
import random
import time

import requests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.environ.get(
        "SENSETRACK_URL", "http://127.0.0.1:5000/api/readings"
    ))
    parser.add_argument("--device-id", type=int, default=int(os.environ.get(
        "SENSETRACK_DEVICE_ID", "0"
    )))
    parser.add_argument("--interval", type=float, default=5.0)
    args = parser.parse_args()
    token = os.environ.get("SENSETRACK_DEVICE_TOKEN")
    if not token:
        parser.error("Set SENSETRACK_DEVICE_TOKEN before starting the simulator.")
    if args.device_id < 1:
        parser.error("Set --device-id or SENSETRACK_DEVICE_ID to an existing device ID.")
    if args.interval <= 0:
        parser.error("--interval must be greater than zero.")

    headers = {"X-Device-Token": token}
    print("Sending synthetic simulator data. These are not physical sensor readings.")
    while True:
        payload = {
            "device_id": args.device_id,
            "source": "simulator",
            "temperature": round(random.uniform(20, 32), 1),
            "humidity": round(random.uniform(35, 75), 1),
            "light": round(random.uniform(15, 90), 1),
            "smoke": round(random.uniform(0, 40), 2),
        }
        response = requests.post(args.url, json=payload, headers=headers, timeout=5)
        response.raise_for_status()
        print(
            "Synthetic reading stored for device "
            f"{args.device_id} at {time.strftime('%H:%M:%S')}."
        )
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
