#!/usr/bin/env bash
# Run with the disposable reliability lab started. Compare same fixture,
# workload and policy, changing only the number of API replicas.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a
source .env.reliability
set +a
lab=(docker compose --env-file .env.reliability -f compose.reliability.yml -p bankflow-reliability)
out=test-results/reliability/compare
mkdir -p "$out"
export BANKFLOW_RATE="${BANKFLOW_RATE:-100}"
export BANKFLOW_DURATION="${BANKFLOW_DURATION:-20s}"
export BANKFLOW_PREALLOCATED_VUS="${BANKFLOW_PREALLOCATED_VUS:-30}"
export BANKFLOW_MAX_VUS="${BANKFLOW_MAX_VUS:-80}"
# Verify both replicas using a login and snapshot before changing the topology.
ready() {
  python3 - "$1" <<'PY'
import os,sys,json,urllib.request,time
target=set(sys.argv[1].split(','))
for _ in range(60):
 try:
  def req(path, body=None, token=None):
   headers={'Content-Type':'application/json'}
   if token: headers['Authorization']='Bearer '+token
   return urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8084/api/'+path,
       data=None if body is None else json.dumps(body).encode(), headers=headers),timeout=3)
  with req('login', {'username':'maya','password':os.environ['MAKER_PASSWORD']}) as r: token=json.load(r)['token']
  observed=set()
  for i in range(8):
   with req('snapshot', token=token) as r: observed.add(r.headers['X-BankFlow-Instance'])
  if observed==target: sys.exit(0)
 except Exception:
  pass
 time.sleep(1)
raise SystemExit('Expected replica set not ready')
PY
}
run_k6() {
  local name="$1" expected="$2"
  export BANKFLOW_EXPECT_REPLICA="$expected"
  if command -v k6 >/dev/null; then
    k6 run --summary-export="$out/$name.json" reliability/k6/snapshot.js | tee "$out/$name.txt"
  else
    # Linux CI runner only. macOS uses native k6.
    docker run --rm --network host --user "$(id -u):$(id -g)" \
      --env MAKER_PASSWORD --env BANKFLOW_RATE --env BANKFLOW_DURATION \
      --env BANKFLOW_PREALLOCATED_VUS --env BANKFLOW_MAX_VUS --env BANKFLOW_EXPECT_REPLICA \
      -v "$PWD/reliability/k6:/scripts:ro" -v "$PWD/$out:/results" \
      grafana/k6:0.57.0 run --summary-export="/results/$name.json" /scripts/snapshot.js | tee "$out/$name.txt"
  fi
}
restore() { "${lab[@]}" start api-b >/dev/null || true; }
ready api-a,api-b
trap restore EXIT
"${lab[@]}" stop api-b
ready api-a
run_k6 one api-a
"${lab[@]}" start api-b
ready api-a,api-b
run_k6 two ""
python3 - "$out" <<'PY'
import json,sys,pathlib
p=pathlib.Path(sys.argv[1])
def summary(name):
 m=json.loads((p/f'{name}.json').read_text())['metrics']
 def val(key,field):
  v=m[key]; return v.get('values',v)[field]
 return {'configuration':name, 'iterations':val('iterations','count'),
         'snapshot_p95_ms':val('http_req_duration{endpoint:snapshot}','p(95)'),
         'snapshot_error_rate':val('http_req_failed{endpoint:snapshot}','value') if 'value' in m['http_req_failed{endpoint:snapshot}'].get('values',m['http_req_failed{endpoint:snapshot}']) else val('http_req_failed{endpoint:snapshot}','rate'),
         'api_a_reads':val('replica_a_reads','count'), 'api_b_reads':val('replica_b_reads','count'),
         'dropped':val('dropped_iterations','count') if 'dropped_iterations' in m else 0}
a,b=summary('one'),summary('two')
assert a['api_a_reads']>0 and a['api_b_reads']==0
assert b['api_a_reads']>0 and b['api_b_reads']>0
assert a['dropped']==b['dropped']==0
(p/'comparison.json').write_text(json.dumps([a,b],indent=2)+'\n')
print(json.dumps([a,b],indent=2))
PY
