#!/usr/bin/env python3
"""Validate real Argo CD GitOps reconciliation and correlated HTTP/JDBC traces."""
import json
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]
CONTEXT = "kind-bankflow-gitops"
NS = "bankflow-lab"
OBS = "bankflow-observability"
K = ["kubectl", "--kubeconfig", str(ROOT / ".bankflow-gitops-kubeconfig"), "--context", CONTEXT]
PRIVATE = ROOT / ".bankflow-gitops"
APP_URL = "https://127.0.0.1:18445"
JAEGER_URL = "http://127.0.0.1:16687"

def run(args, timeout=30):
    return subprocess.run(args, cwd=ROOT, check=True, text=True,
                          capture_output=True, timeout=timeout).stdout.strip()

def k(ns, *args):
    return run(K + ["-n", ns, *args])

def obj(ns, resource, name):
    return json.loads(k(ns, "get", resource, name, "-o", "json"))

def until(check, label, timeout=180):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            result = check()
            if result:
                return result
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            pass
        time.sleep(1)
    raise AssertionError("Timed out: " + label)

def deployment_ready(ns, name, replicas):
    d = obj(ns, "deployment", name)
    spec, status = d["spec"], d.get("status", {})
    return (spec["replicas"] == replicas and status.get("readyReplicas", 0) == replicas
            and status.get("updatedReplicas", 0) == replicas
            and status.get("observedGeneration", 0) >= d["metadata"]["generation"])

def synced(name, revision):
    app = obj("argocd", "application", name)
    status = app.get("status", {})
    return (status.get("sync", {}).get("status") == "Synced"
            and status.get("sync", {}).get("revision") == revision
            and status.get("health", {}).get("status") == "Healthy")

@contextmanager
def forward(ns, svc, local, remote):
    # Refuse to talk to an unrelated service at a busy local port.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", local))
    proc = subprocess.Popen(K + ["-n", ns, "port-forward", "--address", "127.0.0.1",
                                "svc/" + svc, f"{local}:{remote}"],
                            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        def ready():
            if proc.poll() is not None:
                raise RuntimeError("Port forward exited: " + svc)
            with socket.create_connection(("127.0.0.1", local), timeout=2):
                return True
        until(ready, svc + " port forward", 30)
        yield
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

def app_request(path, ctx, body=None, token=None, trace_id=None):
    headers = {"Content-Type": "application/json", "Connection": "close"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if trace_id:
        headers["traceparent"] = "00-" + trace_id + "-" + secrets.token_hex(8) + "-01"
    req = urllib.request.Request(APP_URL + path, data=None if body is None else json.dumps(body).encode(),
                                 headers=headers)
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=8) as response:
            return response.status, json.loads(response.read()), response.headers.get("X-BankFlow-Instance")
    except urllib.error.HTTPError as err:
        return err.code, {}, err.headers.get("X-BankFlow-Instance")

def tags(span):
    return {entry["key"]: entry["value"] for entry in span.get("tags", [])}

def ancestors(span, by_id):
    seen, todo = set(), [span]
    while todo:
        for ref in todo.pop().get("references", []):
            sid = ref.get("spanID")
            if sid in by_id and sid not in seen:
                seen.add(sid)
                todo.append(by_id[sid])
    return seen

def trace_summary(trace_id, status, need_db, pod):
    def retrieve():
        with urllib.request.urlopen(JAEGER_URL + "/api/traces/" + trace_id, timeout=5) as r:
            result = json.load(r)
        if not result.get("data"):
            return None
        trace = result["data"][0]
        if trace.get("traceID") != trace_id:
            return None
        spans = trace.get("spans", [])
        by_id = {s["spanID"]: s for s in spans}
        server = []
        databases = []
        forbidden = {"db.statement", "db.query.text", "http.request.header.authorization",
                     "http.request.header.cookie", "url.query"}
        for span in spans:
            t = tags(span)
            assert not forbidden.intersection(t), "Sensitive trace attributes were not removed"
            process = trace.get("processes", {}).get(span["processID"], {})
            if process.get("serviceName") != "bankflow-api":
                continue
            response = t.get("http.response.status_code", t.get("http.status_code"))
            if t.get("span.kind") == "server" and str(response) == str(status):
                server.append(span)
            if str(t.get("db.system.name", t.get("db.system",""))).lower() in ("postgresql","postgres"):
                databases.append(span)
        if not server:
            return None
        descendants = [db for db in databases if any(s["spanID"] in ancestors(db, by_id) for s in server)]
        if need_db and not descendants:
            return None
        return {"trace_id":trace_id,"http_status":status,"pod":pod,"span_count":len(spans),
                "linked_database_spans":len(descendants),
                "http_server_duration_ms":round(server[0]["duration"]/1000,3)}
    return until(retrieve, "correlated Jaeger trace " + trace_id, 120)

def verify_hardened_workloads():
    """Inspect actual ready pods; for shell-capable images also verify mount and UID."""
    expected = [(NS, "app.kubernetes.io/component=api", 2, 10001, True),
                (NS, "app.kubernetes.io/component=db", 1, 70, True),
                (NS, "app.kubernetes.io/component=ui", 1, 10001, True),
                (OBS, "app=jaeger", 1, 10001, False),
                (OBS, "app=otel-collector", 1, 10001, False)]
    checked = []
    for ns, selector, count, uid, shell in expected:
        pods = json.loads(k(ns, "get", "pods", "-l", selector, "-o", "json"))["items"]
        active = [p for p in pods if not p["metadata"].get("deletionTimestamp")]
        assert len(active) == count, (selector, len(active), count)
        for pod in active:
            spec = pod["spec"]
            name = pod["metadata"]["name"]
            assert spec.get("automountServiceAccountToken") is False, name
            assert spec["securityContext"]["runAsNonRoot"] is True, name
            assert spec["securityContext"]["runAsUser"] == uid, name
            assert all(c.get("ready") for c in pod["status"]["containerStatuses"]), name
            for c in spec["containers"]:
                security = c["securityContext"]
                assert security["runAsUser"] == uid and security["runAsGroup"] == uid, name
                assert security["runAsNonRoot"] and security["readOnlyRootFilesystem"], name
                assert security["allowPrivilegeEscalation"] is False and security["privileged"] is False, name
                assert "ALL" in security["capabilities"]["drop"], name
                assert security["seccompProfile"]["type"] == "RuntimeDefault", name
                if shell:
                    # Verify the actual root mount, not just a failed write due to Unix permissions.
                    proof = k(ns, "exec", name, "-c", c["name"], "--", "sh", "-ec",
                              "id -u; awk '$2==\"/\" {print $4}' /proc/mounts; "
                              "f=$(mktemp /tmp/bankflow-check.XXXXXX); rm -f \"$f\"")
                    lines = proof.splitlines()
                    assert int(lines[0]) == uid and "ro" in lines[1].split(","), (name, proof)
                checked.append({"namespace": ns, "pod": name, "container": c["name"],
                                "uid": uid, "read_only_root": True, "runtime_mount_verified": shell})
    print("PASS: non-root, read-only root filesystem, dropped capabilities and RuntimeDefault seccomp on all six ready pods", flush=True)
    return checked

def main():
    revision = run(["git", "rev-parse", "HEAD"])
    assert "bankflow-gitops" in run(["kind","get","clusters"]).splitlines()
    server = run(K + ["config", "view", "--minify", "-o", "jsonpath={.clusters[0].cluster.server}"])
    assert server.startswith(("https://127.0.0.1:", "https://localhost:"))
    for name in ("bankflow", "bankflow-observability"):
        until(lambda: synced(name, revision), name + " Argo CD healthy and synced", 600)
    until(lambda: deployment_ready(NS, "bankflow-api", 2), "two API replicas")
    print("PASS: both Argo CD Applications Healthy/Synced at exact Git commit", revision[:12], flush=True)
    hardened = verify_hardened_workloads()
    # Trigger drift, not a manual sync or Helm upgrade. Only this lab is affected.
    patch = json.loads(k(NS, "patch", "deployment", "bankflow-api", "--type=merge",
                         "-p", '{"spec":{"replicas":1}}', "-o", "json"))
    assert patch["spec"]["replicas"] == 1
    start = time.monotonic()
    until(lambda: deployment_ready(NS, "bankflow-api", 2) and synced("bankflow", revision),
          "Argo CD self-healed live drift", 300)
    heal = round(time.monotonic()-start,2)
    print(f"PASS: Argo CD automatically restored 1 -> 2 ready replicas in {heal}s", flush=True)

    ctx = ssl.create_default_context(cafile=str(PRIVATE / "ca.crt"))
    ctx.verify_flags |= ssl.VERIFY_X509_STRICT
    with forward(NS, "bankflow-ui", 18445, 443), forward(OBS, "jaeger", 16687, 16686):
        code, login, _ = app_request("/api/login",ctx,{"username":"maya","password":(PRIVATE/"maker").read_text()})
        assert code == 200 and login.get("token")
        token = login["token"]
        found = {}
        for _ in range(40):
            tid = secrets.token_hex(16)
            status, data, pod = app_request("/api/snapshot",ctx,token=token,trace_id=tid)
            assert status == 200 and isinstance(data.get("accounts"),list) and pod
            found.setdefault(pod,tid)
            if len(found) >= 2:
                break
        assert len(found)==2, "Expected traffic to both API replicas"
        traces = [trace_summary(tid,200,True,pod) for pod,tid in found.items()]
        print("PASS: real authenticated HTTPS snapshots from two replicas; each W3C trace links an HTTP server span to PostgreSQL JDBC spans", flush=True)
        denied_id=secrets.token_hex(16)
        status,_,pod=app_request("/api/snapshot",ctx,trace_id=denied_id)
        assert status==401
        denied=trace_summary(denied_id,401,False,pod)
        assert denied["linked_database_spans"]==0,"Unauthorized read reached the database"
        print("PASS: unauthorized request traced as HTTP 401 without a linked database span; sensitive attributes redacted",flush=True)
        evidence={"git_revision":revision, "argocd_apps":2,"argocd_synced_healthy":True,
                  "drift_replicas":1,"reconciled_replicas":2,"self_heal_seconds":heal,
                  "tls_verified":True,"authenticated_traces":traces,"unauthenticated_trace":denied,
                  "sensitive_attributes_absent":True, "hardened_containers":hardened}
    out=ROOT/"test-results"/"gitops"
    out.mkdir(parents=True,exist_ok=True)
    (out/"verification.json").write_text(json.dumps(evidence,indent=2)+"\n")
    print("Measured evidence: test-results/gitops/verification.json",flush=True)

if __name__=="__main__":
    main()
