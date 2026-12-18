// Smoke test: one virtual user for 30 seconds, checks that the service answers.
// Run: k6 run k6/smoke.js
import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000';

export const options = {
  vus: 1,
  duration: '30s',
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<300'],
  },
};

export default function () {
  const res = http.get(`${BASE_URL}/api/v1/hello`);
  check(res, {
    'status is 200': (r) => r.status === 200,
    'body says hello': (r) => r.json('message') === 'hello',
  });
  sleep(0.5);
}
