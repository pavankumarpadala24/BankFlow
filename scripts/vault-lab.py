#!/usr/bin/env python3
"""Local TLS Vault bootstrap and least-privilege verification; no credential output."""
import argparse
import base64
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / ".bankflow-vault"
LAB = ["docker", "compose", "-f", "compose.vault.yml", "-p", "bankflow-vault"]
VAULT = "https://127.0.0.1:8205/v1/"
WEB = "https://127.0.0.1:8445"

def context():
    ctx = ssl.create_default_context(cafile=str(PRIVATE / "ca.crt"))
    ctx.verify_flags |= ssl.VERIFY_X509_STRICT
    return ctx

def http(url, body=None, method=None, headers=None, expected=(200,)):
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type":"application/json", **(headers or {})}, method=method)
    try:
        with urllib.request.urlopen(req, context=context(), timeout=8) as response:
            status, raw, response_headers = response.status, response.read(), response.headers
    except urllib.error.HTTPError as error:
        status, raw, response_headers = error.code, error.read(), error.headers
    if status not in expected:
        # Never log potentially sensitive response bodies.
        raise AssertionError(f"Unexpected HTTP {status} for {url}")
    return status, json.loads(raw) if raw else {}, response_headers

def vault(path, token=None, body=None, method=None, expected=(200,204)):
    return http(VAULT+path,body,method,{"X-Vault-Token":token} if token else {},expected)[:2]

def health():
    return vault("sys/health",expected=(200,501,503))

def until(fn, label, timeout=100):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        try:
            value=fn()
            if value: return value
        except (OSError, urllib.error.URLError, AssertionError):
            pass
        time.sleep(1)
    raise AssertionError("Timed out: "+label)

def compose(*args):
    return subprocess.run(LAB+list(args),cwd=ROOT,check=True,text=True,capture_output=True,timeout=90).stdout.strip()

def private_write(path, value):
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,"w") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp,path)
    finally:
        if os.path.exists(temp): os.unlink(temp)

def operator():
    path=PRIVATE/"operator.json"
    if not path.is_file():
        raise AssertionError("Vault already initialized but local operator key missing; do not reset data.")
    return json.loads(path.read_text())

def unseal():
    status,_=until(health,"TLS Vault health")
    if status==503:
        vault("sys/unseal",body={"key":operator()["key"]},method="PUT")
    until(lambda:health()[0]==200,"unsealed Vault")

def bootstrap():
    state,_=until(health,"Vault TLS listener")
    if state==501:
        if (PRIVATE/"operator.json").exists():
            raise AssertionError("Operator file exists but Vault storage is uninitialized; refuse to overwrite.")
        _,init=vault("sys/init",body={"secret_shares":1,"secret_threshold":1},method="PUT")
        private_write(PRIVATE/"operator.json",json.dumps({"key":init["keys_base64"][0],"root":init["root_token"]}))
    unseal()
    root=operator()["root"]
    mounts=vault("sys/mounts",root)[1]
    if "bankflow/" not in mounts.get("data",mounts):
        vault("sys/mounts/bankflow",root,{"type":"kv","options":{"version":"2"}})
    methods=vault("sys/auth",root)[1]
    if "approle/" not in methods.get("data",methods):
        vault("sys/auth/approle",root,{"type":"approle"})
    values={
        "api":{"maker":secrets.token_hex(24),"checker":secrets.token_hex(24),
               "jwt":base64.b64encode(secrets.token_bytes(32)).decode()},
        "database":{"password":secrets.token_hex(24)}
    }
    for name,data in values.items():
        if vault("bankflow/data/"+name,root,expected=(200,404))[0]==404:
            vault("bankflow/data/"+name,root,{"options":{"cas":0},"data":data})
    for name,paths in {"api":["api","database"],"db":["database"]}.items():
        role="bankflow-"+name
        policy="\n".join('path "bankflow/data/'+path+'" { capabilities = ["read"] }' for path in paths)
        vault("sys/policies/acl/"+role,root,{"policy":policy},method="PUT")
        vault("auth/approle/role/"+role,root,{"token_policies":[role],"token_ttl":"5m",
              "token_max_ttl":"10m","secret_id_ttl":"1h","secret_id_num_uses":0})
        _,rid=vault("auth/approle/role/"+role+"/role-id",root)
        _,sid=vault("auth/approle/role/"+role+"/secret-id",root,{})
        private_write(PRIVATE/(name+"-role")/"role_id",rid["data"]["role_id"])
        private_write(PRIVATE/(name+"-role")/"secret_id",sid["data"]["secret_id"])
    print("PASS: TLS Vault initialized/unsealed, KV v2 data retained, scoped AppRoles issued",flush=True)

def approle(name):
    directory=PRIVATE/(name+"-role")
    _,result=vault("auth/approle/login",body={"role_id":(directory/"role_id").read_text(),
                  "secret_id":(directory/"secret_id").read_text()})
    auth=result["auth"]
    assert 0 < auth["lease_duration"] <= 600
    return auth["client_token"]

def scoped_values():
    api=approle("api")
    db=approle("db")
    try:
        assert vault("bankflow/data/api",expected=(403,))[0]==403
        assert vault("bankflow/data/api",db,expected=(403,))[0]==403
        assert vault("bankflow/data/api",api)[0]==200
        api_data=vault("bankflow/data/api",api)[1]["data"]["data"]
        db_data=vault("bankflow/data/database",db)[1]["data"]["data"]
        assert vault("bankflow/data/database",api)[1]["data"]["data"]==db_data
        for token, paths in ((api,["bankflow/data/api","bankflow/data/database"]),
                              (db,["bankflow/data/database"])):
            for path in paths:
                _,result=vault("sys/capabilities-self",token,{"paths":[path]})
                caps=result.get("data",result)
                assert caps.get(path,caps.get("capabilities"))==["read"]
            assert vault("bankflow/data/not-authorized",token,expected=(403,))[0]==403
        return api_data,db_data
    finally:
        for token in (api,db):
            vault("auth/token/revoke-self",token,{})

def application(api):
    _,login,_=http(WEB+"/api/login",{"username":"maya","password":api["maker"]})
    token=login["token"]
    replicas=set()
    for _ in range(12):
        _,data,headers=http(WEB+"/api/snapshot",headers={"Authorization":"Bearer "+token})
        assert isinstance(data["accounts"],list)
        replicas.add(headers.get("X-BankFlow-Instance"))
    return replicas=={"api-a","api-b"}

def verify(restart):
    initial=scoped_values()
    print("PASS: expiring AppRole tokens; unauthorized, cross-role and unrelated reads denied; policies read-only",flush=True)
    until(lambda:application(initial[0]),"authenticated reads from both replicas")
    def jdbc_tls():
        out=compose("exec","-T","db","psql","-X","-qAt","-U","bankflow","-d","bankflow",
                    "-c","SELECT count(*) || '|' || count(*) FILTER (WHERE s.ssl) FROM pg_stat_activity a JOIN pg_stat_ssl s USING(pid) WHERE a.application_name='bankflow-vault-api'")
        total,encrypted=map(int,out.split("|"))
        return total>=2 and total==encrypted
    until(jdbc_tls,"encrypted JDBC clients")
    for service in ("api-a","api-b","db","ui"):
        cid=compose("ps","-q",service)
        info=json.loads(subprocess.check_output(["docker","inspect",cid],text=True))[0]
        keys={entry.split("=",1)[0] for entry in info["Config"]["Env"]}
        assert not keys.intersection({"VAULT_TOKEN","VAULT_ROLE_ID","VAULT_SECRET_ID","MAKER_PASSWORD",
                                     "CHECKER_PASSWORD","BANKFLOW_JWT_SECRET","SPRING_DATASOURCE_PASSWORD","POSTGRES_PASSWORD"})
        mounts=info["Mounts"]
        assert not any("operator.json" in m["Source"] or "-role" in m["Source"] for m in mounts)
        if service.startswith("api-"):
            assert any(m["Destination"]=="/run/vault-api" and not m["RW"] for m in mounts)
        if service=="db":
            assert any(m["Destination"]=="/run/vault-db" and not m["RW"] for m in mounts)
    print("PASS: Vault-rendered file secrets, both API replicas and encrypted JDBC; no operator or AppRole credentials in workloads",flush=True)
    evidence={"verified_tls":True,"kv_version":2,"approle_token_expiration_verified":True,
              "unauthorized_reads_denied":True,"cross_role_denied":True,"read_only_policy":True,
              "api_replicas":2,"encrypted_jdbc":True,"secrets_not_in_static_environment":True,
              "persistent_vault_restart_verified":False}
    if restart:
        compose("restart","vault")
        until(lambda:health()[0]==503,"sealed after Vault restart")
        until(lambda:application(initial[0]),"application reads with existing rendered data while Vault sealed")
        unseal()
        assert scoped_values()==initial
        evidence["persistent_vault_restart_verified"]=True
        evidence["workload_reads_while_vault_sealed"]=True
        print("PASS: Vault restart sealed; app continued reads; unseal restored identical KV data",flush=True)
    out=ROOT/"test-results"/"vault"
    out.mkdir(parents=True,exist_ok=True)
    (out/"verification.json").write_text(json.dumps(evidence,indent=2)+"\n")
    print("Measured evidence: test-results/vault/verification.json",flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("command",choices=["bootstrap","verify"])
    p.add_argument("--restart",action="store_true")
    args=p.parse_args()
    if args.command=="bootstrap": bootstrap()
    else: verify(args.restart)
