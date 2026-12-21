"""HTTP integration checks. Use only against a disposable local Compose project."""
import os
from concurrent.futures import ThreadPoolExecutor
import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from uuid import uuid4
from time import sleep

BASE = "http://127.0.0.1:8083/api"
tokens={}
def call(user="maya", path="/snapshot", body=None, key=None):
    headers = {"X-BankFlow": "1", "Content-Type": "application/json"}
    if user in tokens:
        headers["Authorization"]="Bearer "+tokens[user]
    if key:
        headers["Idempotency-Key"] = key
    request = Request(BASE+path, data=None if body is None else json.dumps(body).encode(), headers=headers)
    try:
        with urlopen(request, timeout=10) as response:
            return response.status, json.load(response)
    except HTTPError as err:
        return err.code, err.read().decode()

for _ in range(60):
    try:
        status, start = call(None)
        if status == 401:
            break
    except URLError:
        pass
    sleep(2)
else:
    raise RuntimeError("BankFlow API did not start. Inspect docker compose logs.")

assert call(None,"/login",{"username":"maya","password":"wrong"})[0]==401
for user,role in [("maya","MAKER"),("ravi","CHECKER")]:
    status,session=call(None,"/login",{"username":user,"password":os.environ[role+"_PASSWORD"]})
    assert status==200 and session["role"]==role and session["username"]==user
    tokens[user]=session["token"]
status,start=call()
assert status==200
times=[e["time"] for e in start["events"]]
from datetime import datetime
parsed=[datetime.fromisoformat(t.replace('Z','+00:00')) for t in times]
assert parsed==sorted(parsed,reverse=True)
def balances(data):
    return {a["id"]: a["balance"] for a in data["accounts"]}
def review(key, decision="APPROVE", user="ravi"):
    return call(user,"/transfers/"+key+"/decision",{"decision":decision,"note":"Checked test reference"})[0]
def race(fn, keys):
    with ThreadPoolExecutor(max_workers=2) as pool:
        return sorted(pool.map(fn, keys))

before=balances(start)
order={"source":4101,"destination":4102,"amount":1234,"memo":"API check"}
key=str(uuid4())
def submit(k):
    return call("maya","/transfers",order,k)[0]

assert call("ravi","/transfers",order,key)[0]==403
assert call("maya","/transfers",dict(order,amount=1.25),key)[0]==400
assert race(submit,[key,key])==[200,200]
assert call("maya","/transfers",dict(order,amount=999),key)[0]==409
assert review(key,user="maya")==403
assert balances(call()[1])==before
assert race(review,[key,key])==[200,409]
data=call()[1]
after=balances(data)
assert after[4101]==before[4101]-1234 and after[4102]==before[4102]+1234
assert sum(before.values())==sum(after.values())
assert [e["action"] for e in data["events"] if e["transfer"]==key]==["POSTED","SUBMITTED"]
# Two different requests both clear the initial check, only one can settle.
keys=[str(uuid4()),str(uuid4())]
order["amount"]=after[4101]//2+1
for k in keys:
    assert submit(k)==200
assert race(review,keys)==[200,409]
data=call()[1]
assert sum(balances(data).values())==sum(before.values())
pending=[t["id"] for t in data["transfers"] if t["id"] in keys and t["status"]=="PENDING"]
assert len(pending)==1 and review(pending[0],"REJECT")==200
assert balances(call()[1])==balances(data)
# Daily limit concurrency: both orders fit available funds together, but breach the cap.
order.update(source=4103, destination=4102, amount=26000000, memo="Daily limit test")
keys=[str(uuid4()),str(uuid4())]
for k in keys:
    assert submit(k)==200
assert call("ravi","/transfers/"+keys[0]+"/decision",{"decision":"APPROVE"})[0]==400
assert race(review,keys)==[200,409]
final=call()[1]
assert final["remaining"]["4103"]==24000000
assert sum(balances(final).values())==sum(before.values())
assert all("High value" in t["flags"] for t in final["transfers"] if t["id"] in keys)
print("API integration checks passed")
