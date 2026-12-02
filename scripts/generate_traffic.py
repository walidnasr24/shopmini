"""Generates traffic so the Grafana dashboards have data.

Usage:  python3 scripts/generate_traffic.py http://localhost 120
        (base URL, duration in seconds). No external packages needed.
"""
import json
import random
import sys
import time
import urllib.error
import urllib.request

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://localhost"
DURATION = int(sys.argv[2]) if len(sys.argv) > 2 else 60
PRODUCTS = ["laptop", "keyboard", "mouse", "monitor", "headset"]


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + "/api" + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, None


user_ids = []
end = time.time() + DURATION
counts = {}
while time.time() < end:
    action = random.random()
    if action < 0.15 or not user_ids:
        n = random.randint(1, 10**9)
        status, body = call("POST", "/users", {"name": f"user{n}", "email": f"user{n}@example.com"})
        if status == 201:
            user_ids.append(body["id"])
    elif action < 0.45:
        status, _ = call("POST", "/orders", {"user_id": random.choice(user_ids),
                                             "product": random.choice(PRODUCTS),
                                             "quantity": random.randint(1, 5)})
    elif action < 0.55:
        status, _ = call("POST", "/orders", {"user_id": 999999, "product": "ghost", "quantity": 1})  # expected 400
    elif action < 0.75:
        status, _ = call("GET", "/users")
    else:
        status, _ = call("GET", "/orders")
    counts[status] = counts.get(status, 0) + 1
    time.sleep(0.1)

print("Responses by status code:", dict(sorted(counts.items())))
