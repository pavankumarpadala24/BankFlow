"""Check the running local Phase 4 demo without writing a transfer or decision."""
from pathlib import Path
import json
from uuid import uuid4
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError

base='http://127.0.0.1:8083/api'
local=build_opener(ProxyHandler({}))
env=dict(line.split('=',1) for line in (Path(__file__).resolve().parents[1]/'.env').read_text().splitlines()
         if '=' in line and not line.startswith('#'))
def request(path, expected, token=None, payload=None):
    headers={'Content-Type':'application/json','X-BankFlow':'1','Idempotency-Key':str(uuid4())}
    if token:
        headers['Authorization']='Bearer '+token
    body=None if payload is None else json.dumps(payload).encode()
    try:
        with local.open(Request(base+path, data=body, headers=headers),timeout=10) as r:
            code,data=r.status,json.load(r)
    except HTTPError as e:
        code,data=e.code,{}
    if code!=expected:
        raise RuntimeError(f'{path} returned {code}. Expected {expected}.')
    return data

request('/snapshot',401)
tokens={}
for user,role in [('maya','MAKER'),('ravi','CHECKER')]:
    info=request('/login',200,payload={'username':user,'password':env[role+'_PASSWORD']})
    if info['role']!=role: raise RuntimeError('Wrong login role')
    tokens[user]=info['token']
data=request('/snapshot',200,tokens['maya'])
# Deliberately invalid order and nonexistent target. Neither can move funds.
request('/transfers',403,tokens['ravi'],{'source':4101,'destination':4101,'amount':0,'memo':'Permission check'})
request('/transfers/'+str(uuid4())+'/decision',403,tokens['maya'],{'decision':'APPROVE'})
if data['dailyCap']!=50000000 or data['highValue']!=10000000:
    raise RuntimeError('Check sandbox thresholds')
if any('flags' not in t for t in data['transfers']):
    raise RuntimeError('Missing risk flags')
print('Both logins and API permissions passed. No transfers changed.')
print('Transfers:',len(data['transfers']),'| Ledger total in INR:',sum(a['balance'] for a in data['accounts'])/100)
