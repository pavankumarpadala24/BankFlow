import http from 'k6/http';
import { check, fail } from 'k6';
import exec from 'k6/execution';

// Run only against the disposable local reliability stack, never a real bank.
const base = __ENV.BANKFLOW_URL || 'http://127.0.0.1:8084';
if (base !== 'http://127.0.0.1:8084' && base !== 'http://localhost:8084') {
  throw new Error('Expected the loopback BankFlow reliability lab on port 8084');
}
export const options = {
  scenarios: {
    baseline: {
      executor: 'constant-arrival-rate',
      rate: Number(__ENV.BANKFLOW_RATE || 20),
      timeUnit: '1s',
      duration: __ENV.BANKFLOW_DURATION || '20s',
      preAllocatedVUs: 8,
      maxVUs: 30,
    },
  },
  thresholds: {
    'http_req_duration{endpoint:snapshot}': ['p(95)<1000'],
    'http_req_failed{endpoint:snapshot}': ['rate<0.01'],
    'checks{endpoint:snapshot}': ['rate>0.99'],
    dropped_iterations: ['count==0'],
  },
};

export function setup() {
  if (!__ENV.MAKER_PASSWORD) fail('Load .env.reliability before running');
  const r = http.post(base+'/api/login', JSON.stringify({
    username: 'maya', password: __ENV.MAKER_PASSWORD,
  }), { headers: { 'Content-Type': 'application/json' }, tags: { endpoint: 'login' } });
  if (r.status !== 200) fail('Sandbox login failed');
  return { token: r.json('token') };
}

export default function ({ token }) {
  // Fail explicitly if a k6 CLI/environment execution shortcut overrides the scenario.
  if (exec.scenario.name !== 'baseline' || exec.scenario.executor !== 'constant-arrival-rate') {
    exec.test.abort('Expected the baseline constant-arrival-rate scenario. Remove k6 duration/VU overrides and use BANKFLOW_RATE/BANKFLOW_DURATION.');
  }
  const r = http.get(base+'/api/snapshot', {
    headers: { Authorization: 'Bearer '+token },
    tags: { endpoint: 'snapshot' },
    timeout: '10s',
  });
  check(r, {
    'snapshot 200': res => res.status === 200,
    'known replica': res => {
      const header = Object.keys(res.headers).find(h => h.toLowerCase() === 'x-bankflow-instance');
      return ['api-a','api-b'].includes(res.headers[header]);
    },
    'ledger shape': res => {
      try { return Array.isArray(res.json('accounts')) && Array.isArray(res.json('transfers')); }
      catch (_) { return false; }
    },
  }, { endpoint: 'snapshot' });
}
