"""Illustrative independent sensor snapshots, not real failure trajectories."""
import os
import random
import time
from datetime import datetime, timezone
from uuid import uuid4
import httpx

API = os.getenv("API_URL", "http://localhost:8000")

def sample(machine: int, tick: int) -> dict:
    rng = random.Random(machine * 100000 + tick)
    degraded = (tick // 20 + machine) % 4 == 3
    return {"reading_id": str(uuid4()), "machine_id": f"MACHINE_{machine:03d}", "timestamp": datetime.now(timezone.utc).isoformat(), "machine_type": "M", "air_temperature": round(300 + rng.uniform(-2, 2), 2), "process_temperature": round(310 + rng.uniform(-2, 2), 2), "rotational_speed": round(1450 + rng.uniform(-100, 100)), "torque": round((65 if degraded else 40) + rng.uniform(-7, 7), 2), "tool_wear": min(250, (tick * 3 + machine * 17) % 251)}

def main():
    with httpx.Client(timeout=10) as client:
        tick = 0
        while True:
            for machine in range(1, 6):
                try:
                    response = client.post(f"{API}/api/v1/sensors/readings", json=sample(machine, tick))
                    response.raise_for_status()
                    print(machine, response.json(), flush=True)
                except httpx.HTTPError as exc:
                    print("Simulator request failed:", exc, flush=True)
            tick += 1
            time.sleep(5)

if __name__ == "__main__": main()
