// Load test: ramps virtual users up and down, mixes read and write requests.
// Run:  k6 run k6/load.js
//       k6 run -e BASE_URL=http://localhost:8000 -e MAX_VUS=100 k6/load.js
import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000';
const MAX_VUS = Number(__ENV.MAX_VUS || 50);

export const options = {
  stages: [
    { duration: '30s', target: Math.ceil(MAX_VUS * 0.4) }, // warm-up
    { duration: '1m', target: Math.ceil(MAX_VUS * 0.4) },  // steady, moderate load
    { duration: '30s', target: MAX_VUS },                  // ramp to peak
    { duration: '1m', target: MAX_VUS },                   // steady, peak load
    { duration: '30s', target: 0 },                        // ramp-down
  ],
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<500', 'p(99)<1000'],
    checks: ['rate>0.99'],
  },
};

const JSON_HEADERS = { headers: { 'Content-Type': 'application/json' } };

export default function () {
  const dice = Math.random();

  if (dice < 0.8) {
    // 80% - the cheap endpoint without database access
    const res = http.get(`${BASE_URL}/api/v1/hello`, { tags: { name: 'hello' } });
    check(res, { 'hello: status 200': (r) => r.status === 200 });
  } else if (dice < 0.95) {
    // 15% - read from PostgreSQL
    const res = http.get(`${BASE_URL}/api/v1/notes?limit=20`, { tags: { name: 'notes_list' } });
    check(res, { 'notes list: status 200': (r) => r.status === 200 });
  } else {
    // 5% - write to PostgreSQL
    const body = JSON.stringify({ text: `k6 note vu=${__VU} iter=${__ITER}` });
    const res = http.post(`${BASE_URL}/api/v1/notes`, body, Object.assign({ tags: { name: 'notes_create' } }, JSON_HEADERS));
    check(res, { 'notes create: status 201': (r) => r.status === 201 });
  }

  sleep(0.05);
}
