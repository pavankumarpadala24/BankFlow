#!/usr/bin/env python3
"""Verified HTTPS, API rollout and PVC durability; disruptive drills opt-in."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / ".bankflow-kube"
NS = "bankflow-lab"
PORT = 18443
URL = f"https://127.0.0.1:{PORT}"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--context", required=True)
    parser.add_argument("--drill", action="store_true", help="Restart API and DB pods and submit one synthetic order in this disposable lab")
    args = parser.parse_args()
    k = ["kubectl", "--context", args.context, "-n", NS]
    ctx = ssl.create_default_context(cafile=str(PRIVATE / "ca.crt"))
    ctx.verify_flags |= ssl.VERIFY_X509_STRICT

    def kubectl(*commands, timeout=300):
        return subprocess.run(k + list(commands), cwd=ROOT, check=True, text=True,
                              capture_output=True, timeout=timeout).stdout.strip()

    def request(path, body=None, token=None, extra=None):
        headers = {"Content-Type": "application/json", "Connection": "close"}
        if token:
            headers["Authorization"] = "Bearer " + token
        if extra:
            headers.update(extra)
        req = urllib.request.Request(URL + path, headers=headers,
            data=None if body is None else json.dumps(body).encode())
        with urllib.request.urlopen(req, context=ctx, timeout=5) as response:
            return json.loads(response.read()), response.headers.get("X-BankFlow-Instance")

    def wait_for(check, label, timeout=120):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                result = check()
                if result:
                    return result
            except (OSError, urllib.error.URLError, subprocess.CalledProcessError):
                pass
            time.sleep(0.5)
        raise AssertionError("Timed out: " + label)

    def api_pods():
        obj = json.loads(kubectl("get", "pods", "-l", "app.kubernetes.io/instance=bankflow,app.kubernetes.io/component=api", "-o", "json"))
        return {p["metadata"]["name"] for p in obj["items"] if not p["metadata"].get("deletionTimestamp") and any(c["type"] == "Ready" and c["status"] == "True" for c in p["status"].get("conditions", []))}

    # Do not connect to a different local process already bound to this port.
    with socket.socket() as check:
        check.bind(("127.0.0.1", PORT))
    forward = subprocess.Popen(k + ["port-forward", "--address", "127.0.0.1", "svc/bankflow-ui", f"{PORT}:443"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        def verify_tls():
            if forward.poll() is not None:
                raise RuntimeError("kubectl port-forward exited")
            with socket.create_connection(("127.0.0.1", PORT), timeout=2) as peer:
                with ctx.wrap_socket(peer, server_hostname="127.0.0.1") as tls:
                    return tls.version()
        print("PASS: verified HTTPS", wait_for(verify_tls, "port-forward TLS"))
        try:
            request("/api/snapshot")
            raise AssertionError("Unauthenticated snapshot accepted")
        except urllib.error.HTTPError as err:
            assert err.code == 401
        password = (PRIVATE / "maker").read_text().strip()
        token = wait_for(lambda: request("/api/login", {"username": "maya", "password": password})[0]["token"], "login")
        expected = api_pods()
        assert len(expected) >= 2, "Expected at least two ready API pods"
        found = set()
        def snapshot():
            data, pod = request("/api/snapshot", token=token)
            assert isinstance(data["accounts"], list) and isinstance(data["transfers"], list)
            found.add(pod)
            return data
        wait_for(lambda: (snapshot(), found >= expected)[1], "all ready API replicas")
        print("PASS: authenticated snapshot from", len(expected), "ready API pods")
        results = {"api_replicas": len(expected), "tls_verified": True}
        if args.drill:
            # Request only a new synthetic PENDING transfer; do not approve or move money.
            transfer_id = str(uuid4())
            request("/api/transfers", {"source":4101, "destination":4102, "amount":1234, "memo":"Kubernetes PVC drill"},
                    token, {"Idempotency-Key": transfer_id, "X-BankFlow":"1"})
            assert any(t["id"] == transfer_id for t in snapshot()["transfers"])
            # Rolling restart with real requests; no retries are hidden in measurements.
            start = time.monotonic()
            kubectl("rollout", "restart", "deployment/bankflow-api")
            reads = errors = 0
            with ThreadPoolExecutor(max_workers=1) as pool:
                rollout = pool.submit(kubectl, "rollout", "status", "deployment/bankflow-api", "--timeout=240s")
                while not rollout.done():
                    try:
                        snapshot()
                        reads += 1
                    except (OSError, urllib.error.URLError, ValueError):
                        errors += 1
                    time.sleep(0.25)
                rollout.result()
            replacement = api_pods()
            assert len(replacement) >= 2 and not (expected & replacement), "API rollout did not replace all replicas"
            assert reads > 0 and errors == 0, f"Rollout reads={reads}, errors={errors}"
            print(f"PASS: rolling restart replaced API replicas; {reads} successful reads, {errors} failures")
            results.update(rollout_reads=reads, rollout_errors=errors, rollout_seconds=round(time.monotonic()-start, 2))
            pvc_before = kubectl("get", "pvc", "ledger-bankflow-db-0", "-o", "jsonpath={.metadata.uid}")
            db_before = kubectl("get", "pod", "bankflow-db-0", "-o", "jsonpath={.metadata.uid}")
            start = time.monotonic()
            kubectl("delete", "pod", "bankflow-db-0", "--wait=true", "--timeout=120s")
            wait_for(lambda: kubectl("get", "pod", "bankflow-db-0", "-o", "jsonpath={.metadata.uid}") != db_before,
                     "database pod recreated")
            wait_for(lambda: any(t["id"] == transfer_id for t in snapshot()["transfers"]), "persisted synthetic transfer", timeout=180)
            assert kubectl("get", "pvc", "ledger-bankflow-db-0", "-o", "jsonpath={.metadata.uid}") == pvc_before
            print("PASS: restarted database pod, retained PVC and verified synthetic transfer")
            results.update(pvc_retained=True, database_recovery_seconds=round(time.monotonic()-start,2))
        out = ROOT / "test-results" / "kubernetes"
        out.mkdir(parents=True, exist_ok=True)
        (out / "smoke.json").write_text(json.dumps(results, indent=2) + "\n")
    finally:
        forward.terminate()
        try:
            forward.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            forward.kill()
            forward.communicate()

if __name__ == "__main__":
    main()
