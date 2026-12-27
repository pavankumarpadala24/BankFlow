#!/usr/bin/env python3
"""Verify the isolated secure lab, not the original reliability stack."""
import json
import ssl
import socket
import subprocess
import time
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / ".bankflow-secure"
BASE = "https://127.0.0.1:8443"
LAB = ["docker", "compose", "-f", "compose.secure.yml", "-p", "bankflow-secure"]
CONTEXT = ssl.create_default_context(cafile=str(PRIVATE / "ca.crt"))
# Enforce modern X.509 validation even on Python versions that do not default to it.
CONTEXT.verify_flags |= ssl.VERIFY_X509_STRICT

def request(path, body=None, token=None, context=CONTEXT):
    headers = {"Content-Type":"application/json"}
    if token:
        headers["Authorization"] = "Bearer "+token
    req = urllib.request.Request(BASE+path,
        data=None if body is None else json.dumps(body).encode(), headers=headers)
    with urllib.request.urlopen(req, context=context, timeout=10) as r:
        return json.loads(r.read()), r.headers

def compose(*args, check=True):
    return subprocess.run(LAB+list(args), cwd=ROOT, check=check,
                          capture_output=True, text=True, timeout=45)

def sql(service, statement):
    return compose("exec","-T",service,"psql","-X","-qAt","-v","ON_ERROR_STOP=1",
                   "-U","bankflow","-d","bankflow","-c",statement).stdout.strip()

def until(fn, description, timeout=90):
    end = time.monotonic()+timeout
    while time.monotonic()<end:
        try:
            value=fn()
            if value: return value
        except (urllib.error.URLError, subprocess.CalledProcessError, TimeoutError):
            pass
        time.sleep(1)
    raise AssertionError("Timed out: "+description)

def cert_check():
    with socket.create_connection(("127.0.0.1",8443),timeout=5) as peer:
        with CONTEXT.wrap_socket(peer,server_hostname="127.0.0.1") as tls:
            assert tls.version() in ("TLSv1.2","TLSv1.3")
            print("PASS: verified HTTPS",tls.version())
    for ctx, hostname in ((ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT),"127.0.0.1"),
                          (CONTEXT,"invalid.bankflow.test")):
        try:
            with socket.create_connection(("127.0.0.1",8443),timeout=5) as peer:
                with ctx.wrap_socket(peer,server_hostname=hostname):
                    raise AssertionError("Untrusted or wrong-host certificate accepted")
        except ssl.SSLCertVerificationError:
            pass
    print("PASS: untrusted issuer and wrong hostname rejected")

def main():
    cert_check()
    creds={"username":"maya","password":(PRIVATE/"maker").read_text().strip()}
    login=until(lambda:request("/api/login",creds)[0],"secure login")
    token=login["token"]
    def two_replicas():
        found=set()
        for _ in range(8):
            data,h=request("/api/snapshot",token=token)
            assert isinstance(data["accounts"],list)
            found.add(h.get("X-BankFlow-Instance"))
        return found=={"api-a","api-b"}
    until(two_replicas,"both TLS-fronted replicas")
    print("PASS: file-backed login/JWT and both API replicas")
    def encrypted_connections():
        counts=sql("db","SELECT count(*) || '|' || count(*) FILTER (WHERE s.ssl) "
                  "FROM pg_stat_activity a JOIN pg_stat_ssl s USING(pid) "
                  "WHERE a.application_name='bankflow-secure-api'").split("|")
        return len(counts)==2 and int(counts[0])>=2 and counts[0]==counts[1]
    until(encrypted_connections,"verified encrypted JDBC connections")
    until(lambda:sql("db","SELECT count(*) FROM pg_stat_replication r JOIN pg_stat_ssl s USING(pid) "
                     "WHERE r.application_name='bankflow_secure_standby' AND r.state='streaming' AND s.ssl")=="1",
          "TLS WAL stream")
    assert sql("standby","SELECT pg_is_in_recovery()")=="t"
    # No password is supplied: pg_hba must reject a plaintext connection itself.
    rejected=compose("exec","-T","db","psql","-w","host=db dbname=bankflow user=bankflow sslmode=disable",
                     "-c","SELECT 1",check=False)
    assert rejected.returncode!=0 and "pg_hba.conf rejects connection" in rejected.stderr, rejected.stderr
    print("PASS: encrypted JDBC and standby WAL connections; plaintext database connection rejected")
    # Inspect only key names, not actual values. File-backed config means these
    # values do not appear in the static container environment.
    for service in ("api-a","api-b"):
        cid=compose("ps","-q",service).stdout.strip()
        raw=subprocess.check_output(["docker","inspect",cid],text=True)
        keys={e.split("=",1)[0] for e in json.loads(raw)[0]["Config"]["Env"]}
        assert not keys.intersection({"MAKER_PASSWORD","CHECKER_PASSWORD","BANKFLOW_JWT_SECRET",
                                      "SPRING_DATASOURCE_PASSWORD"})
    print("PASS: application secrets supplied by mounted files, not container env values")

if __name__=="__main__": main()
