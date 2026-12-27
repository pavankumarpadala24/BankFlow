#!/usr/bin/env python3
"""Destructive-to-fixture checks against only the isolated local lab (8084/8475)."""
import concurrent.futures
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8084/api"
TOXI = "http://127.0.0.1:8475"
COMPOSE = ["docker", "compose", "--env-file", ".env.reliability",
           "-f", "compose.reliability.yml", "-p", "bankflow-reliability"]
TOKENS = {}

def request(url, body=None, headers=None, method=None, timeout=28):
    req = urllib.request.Request(
        url, data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **(headers or {})}, method=method
    )
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None, response.headers, time.monotonic()-started
    except urllib.error.HTTPError as err:
        raw = err.read()
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        return err.code, data, err.headers, time.monotonic()-started

def api(path, who="maya", body=None, key=None):
    headers = {"Authorization": "Bearer " + TOKENS[who]} if who else {}
    if body is not None:
        headers["X-BankFlow"] = "1"
    if key:
        headers["Idempotency-Key"] = key
    return request(BASE + path, body, headers)

def tox(path, body=None, method=None):
    result = request(TOXI+path, body, method=method)
    assert 200 <= result[0] < 300, (path, result[0])
    return result[1]

def docker(*args):
    return subprocess.run(COMPOSE+list(args), cwd=ROOT, check=True,
                          text=True, capture_output=True, timeout=90).stdout.strip()

def sql(service, stmt):
    return docker("exec", "-T", service, "psql", "-X", "-qAt", "-v",
                  "ON_ERROR_STOP=1", "-U", "bankflow", "-d", "bankflow", "-c", stmt)

def until(predicate, timeout=90, description="condition"):
    end = time.monotonic()+timeout
    last = None
    while time.monotonic() < end:
        try:
            last = predicate()
            if last:
                return last
        except (urllib.error.URLError, TimeoutError, subprocess.CalledProcessError) as e:
            last = type(e).__name__
        time.sleep(1)
    raise AssertionError(f"Timed out waiting for {description}: {last!r}")

def login():
    for user, role in (("maya", "MAKER"), ("ravi", "CHECKER")):
        def attempt():
            status, body, _, _ = request(BASE+"/login",
                {"username": user, "password": os.environ[role+"_PASSWORD"]})
            if status != 200:
                return False
            assert body["role"] == role
            TOKENS[user] = body["token"]
            return True
        until(attempt, description=f"{role} login")

def snap():
    return api("/snapshot")

def states():
    found = {}
    for _ in range(8):
        status, data, _, _ = api("/reliability")
        if status == 200:
            found[data["instance"]] = data
        if set(found)=={"api-a", "api-b"}:
            return found
    return found

def healthy_both():
    replicas = set()
    for _ in range(6):
        status, _, headers, _ = snap()
        if status != 200:
            return False
        replicas.add(headers.get("X-BankFlow-Instance"))
    return replicas=={"api-a", "api-b"}

def race(func, count):
    with concurrent.futures.ThreadPoolExecutor(max_workers=count) as pool:
        return list(pool.map(lambda _: func(), range(count)))

def balance(data):
    return {x["id"]: x["balance"] for x in data["accounts"]}

def check_write_and_replication():
    before = balance(snap()[1])
    key = str(uuid.uuid4())
    # Tiny deterministic transfer, but only on disposable synthetic accounts.
    order = {"source": 4101, "destination": 4102, "amount": 101, "memo": "Replication drill"}
    sent = race(lambda: api("/transfers", body=order, key=key), 2)
    assert [r[0] for r in sent] == [200, 200], [r[0] for r in sent]
    assert all(r[1]["id"] == key for r in sent)
    reviewed = race(lambda: api("/transfers/"+key+"/decision", who="ravi",
        body={"decision": "APPROVE", "note": "Checked lab fixture"}), 2)
    assert sorted(r[0] for r in reviewed) == [200, 409], [r[0] for r in reviewed]
    status, data, _, _ = snap()
    assert status == 200
    after = balance(data)
    assert after[4101] == before[4101]-101 and after[4102] == before[4102]+101
    assert sum(after.values()) == sum(before.values())
    assert sum(e["transfer"] == key and e["action"] == "POSTED" for e in data["events"]) == 1
    lsn = sql("db", "SELECT pg_current_wal_lsn()")
    assert sql("db", "SELECT pg_is_in_recovery()") == "f"
    until(lambda: sql("standby", "SELECT pg_is_in_recovery()") == "t",
          description="standby in recovery")
    until(lambda: sql("standby", f"SELECT COALESCE(pg_last_wal_replay_lsn() >= '{lsn}'::pg_lsn, false)") == "t",
          description="standby replay target")
    assert sql("standby", "SHOW transaction_read_only") == "on"
    assert sql("standby", f"SELECT status FROM transfers WHERE id='{key}'") == "POSTED"
    assert sql("standby", f"SELECT count(*) FROM events WHERE transfer='{key}' AND action='POSTED'") == "1"
    assert sql("standby", "SELECT sum(balance) FROM accounts") == str(sum(after.values()))
    print("PASS: concurrent idempotent writes, exactly-once posting in fixture, and WAL replay")
    print("Primary replication state:", sql("db",
        "SELECT state || ' | lag bytes=' || COALESCE(pg_wal_lsn_diff(pg_current_wal_lsn(),replay_lsn)::text,'unknown') "
        "FROM pg_stat_replication WHERE application_name='bankflow_standby'"))
    return after

def check_faults(expected):
    proxy = tox("/proxies/postgres")
    assert proxy["enabled"] is True
    # Clear only our known toxic if a previous interrupted drill left it.
    for t in proxy.get("toxics", []):
        if t["name"] == "lab_read_stall":
            tox("/proxies/postgres/toxics/lab_read_stall", method="DELETE")
    try:
        tox("/proxies/postgres/toxics", {"name":"lab_read_stall", "type":"timeout",
            "stream":"downstream", "toxicity":1.0, "attributes":{"timeout":0}})
        result = snap()
        assert result[0] == 503, result[0]
        assert result[3] < 23, result[3]
        print(f"PASS: stalled database response ended with 503 in {result[3]:.2f}s")
    finally:
        tox("/proxies/postgres/toxics/lab_read_stall", method="DELETE")
    until(healthy_both, timeout=100, description="recovery from response stall")

    try:
        tox("/proxies/postgres", {"enabled":False})
        failures = race(snap, 12)
        assert all(r[0] == 503 for r in failures), [r[0] for r in failures]
        observed = states()
        assert set(observed) == {"api-a","api-b"}, observed
        assert all(s["circuit"] == "OPEN" for s in observed.values()), observed
        rejected = race(snap, 4)
        assert all(r[0] == 503 and r[3] < 2 for r in rejected), [(r[0],r[3]) for r in rejected]
        assert all(r[2].get("Retry-After") == "5" for r in rejected)
        print("PASS: both circuits open; rejected reads return 503 without a database attempt")
    finally:
        tox("/proxies/postgres", {"enabled":True})

    def recovered():
        if not healthy_both():
            return False
        observed = states()
        return set(observed) == {"api-a","api-b"} and all(
            s["circuit"] == "CLOSED" for s in observed.values())
    until(recovered, timeout=105, description="both circuits close after half-open probes")
    assert balance(snap()[1]) == expected
    print("PASS: database reconnected and both circuits recovered; balances unchanged")

def check_api_loss(expected):
    try:
        docker("stop", "api-a")
        for _ in range(4):
            r = until(lambda: (v if (v:=snap())[0] == 200 else False),
                      timeout=50, description="surviving API")
            assert r[2]["X-BankFlow-Instance"] == "api-b"
            assert balance(r[1]) == expected
        print("PASS: reads continue through api-b when api-a stops")
    finally:
        docker("start", "api-a")
    until(healthy_both, timeout=120, description="both APIs back")

def main():
    login()
    until(healthy_both, description="same JWT accepted by both APIs")
    print("PASS: round-robin routing and cross-instance JWT validation")
    expected = check_write_and_replication()
    check_faults(expected)
    check_api_loss(expected)
    print("Reliability checks passed (local synthetic data)")

if __name__ == "__main__":
    main()
