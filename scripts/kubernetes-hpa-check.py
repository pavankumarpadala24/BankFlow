#!/usr/bin/env python3
"""Measured CPU-driven HPA scale-up and scale-down using authenticated HTTPS reads."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / ".bankflow-kube"
PORT = 18444
URL = f"https://127.0.0.1:{PORT}"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--context", required=True, choices=["kind-bankflow-lab"])
    parser.add_argument("--workers", type=int, default=12, choices=range(2, 25))
    args = parser.parse_args()
    k = ["kubectl", "--context", args.context, "-n", "bankflow-lab"]
    ctx = ssl.create_default_context(cafile=str(PRIVATE / "ca.crt"))
    ctx.verify_flags |= ssl.VERIFY_X509_STRICT

    def kubectl(*command):
        return subprocess.check_output(k + list(command), text=True, cwd=ROOT, timeout=15)
    def hpa():
        return json.loads(kubectl("get", "hpa", "bankflow-api", "-o", "json"))
    def ready():
        return int(json.loads(kubectl("get", "deployment", "bankflow-api", "-o", "json"))["status"].get("readyReplicas",0))
    def cpu(status):
        for metric in status.get("currentMetrics", []):
            if metric.get("type") == "Resource" and metric.get("resource",{}).get("name") == "cpu":
                return metric["resource"]["current"].get("averageUtilization")
        return None
    def active(status):
        return any(c["type"] == "ScalingActive" and c["status"] == "True" for c in status.get("conditions", []))
    def wait_for(check, label, timeout):
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            try:
                result = check()
                if result:
                    return result
            except (OSError, subprocess.SubprocessError, ValueError, KeyError):
                pass
            time.sleep(3)
        raise AssertionError("Timed out: " + label)
    def request(path, body=None, token=None):
        headers = {"Content-Type":"application/json", "Connection":"close"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(URL+path, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
        with urllib.request.urlopen(req, context=ctx, timeout=5) as r:
            return json.loads(r.read())

    obj = hpa()
    minimum = obj["spec"]["minReplicas"]
    maximum = obj["spec"]["maxReplicas"]
    assert minimum >= 2 and maximum > minimum
    target = next(m["resource"]["target"]["averageUtilization"] for m in obj["spec"]["metrics"] if m["type"]=="Resource" and m["resource"]["name"]=="cpu")
    def baseline():
        status = hpa()["status"]
        return active(status) and cpu(status) is not None and status.get("currentReplicas")==minimum and status.get("desiredReplicas")==minimum and ready()==minimum
    wait_for(baseline, "HPA with real CPU metrics and idle minimum replicas", 240)
    print(f"PASS: Metrics API active; idle HPA at {minimum} replicas; target CPU {target}%", flush=True)
    with socket.socket() as check:
        check.bind(("127.0.0.1", PORT))
    forward = subprocess.Popen(k+["port-forward","--address","127.0.0.1","svc/bankflow-ui",f"{PORT}:443"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    stop = threading.Event()
    try:
        def tls():
            if forward.poll() is not None:
                raise RuntimeError("kubectl port-forward exited")
            with socket.create_connection(("127.0.0.1",PORT),timeout=2) as sock:
                with ctx.wrap_socket(sock,server_hostname="127.0.0.1") as conn:
                    return conn.version()
        wait_for(tls, "verified HTTPS port-forward", 60)
        token = wait_for(lambda: request("/api/login",{"username":"maya","password":(PRIVATE/"maker").read_text().strip()})["token"], "authentication", 60)

        def load():
            accepted = failed = 0
            while not stop.is_set():
                try:
                    data = request("/api/snapshot",token=token)
                    assert isinstance(data["accounts"],list)
                    accepted += 1
                except (OSError, urllib.error.URLError, ValueError, AssertionError):
                    failed += 1
                # Bound load concurrency and avoid a tight CPU loop on the host.
                stop.wait(0.025)
            return accepted, failed

        samples = []
        start = time.monotonic()
        peak = minimum
        observed_high_cpu = False
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(load) for _ in range(args.workers)]
            try:
                while time.monotonic()-start < 210:
                    status = hpa()["status"]
                    usage = cpu(status)
                    r = ready()
                    peak = max(peak,r)
                    observed_high_cpu |= usage is not None and usage > target
                    samples.append({"seconds":round(time.monotonic()-start,1),"cpu_utilization_percent":usage,
                                    "desired":status.get("desiredReplicas"),"ready":r})
                    if observed_high_cpu and r > minimum and status.get("desiredReplicas",0)>minimum:
                        break
                    time.sleep(3)
                else:
                    raise AssertionError("HPA did not scale up under real CPU load; inspect resource metrics")
            finally:
                stop.set()
            results = [f.result() for f in futures]
        up_s = round(time.monotonic()-start,2)
        succeeded = sum(x[0] for x in results)
        failed = sum(x[1] for x in results)
        assert succeeded >= 100 and failed/(succeeded+failed) <= 0.05, f"Load errors: {failed}/{succeeded+failed}"
        print(f"PASS: HPA scaled from {minimum} to {peak} ready replicas under authenticated reads; {succeeded} successes, {failed} failures in {up_s}s", flush=True)

        down = time.monotonic()
        def back_to_min():
            status = hpa()["status"]
            usage = cpu(status)
            r = ready()
            samples.append({"seconds":round(time.monotonic()-start,1),"cpu_utilization_percent":usage,
                            "desired":status.get("desiredReplicas"),"ready":r})
            return active(status) and usage is not None and status.get("desiredReplicas")==minimum and status.get("currentReplicas")==minimum and r==minimum
        wait_for(back_to_min, "automatic scale-down after load stopped", 300)
        assert isinstance(request("/api/snapshot",token=token)["accounts"],list)
        down_s = round(time.monotonic()-down,2)
        print(f"PASS: HPA automatically returned to {minimum} ready replicas after {down_s}s of cooling", flush=True)
        evidence = ROOT/"test-results"/"kubernetes"
        evidence.mkdir(parents=True,exist_ok=True)
        (evidence/"hpa.json").write_text(json.dumps({"target_cpu_percent":target,"min_replicas":minimum,
             "peak_ready_replicas":peak,"scale_up_seconds":up_s,"scale_down_seconds":down_s,
             "successful_reads":succeeded,"failed_reads":failed,"samples":samples},indent=2)+"\n")
    finally:
        stop.set()
        forward.terminate()
        try:
            forward.wait(timeout=5)
        except subprocess.TimeoutExpired:
            forward.kill()
            forward.wait()

if __name__ == "__main__":
    main()
