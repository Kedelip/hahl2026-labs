import http from 'k6/http';
import { check } from 'k6';
import exec from 'k6/execution';

const rate = Number(__ENV.RPS || 40);
const duration = __ENV.SECONDS || '120';
const base = __ENV.BASE || 'http://127.0.0.1:8060';
const ids = Number(__ENV.IDS || 100000);
export const options = {
  discardResponseBodies: true,
  summaryTrendStats: ['avg','med','p(95)','p(99)','max'],
  scenarios: { main: {
    executor: 'constant-arrival-rate', rate, timeUnit: '1s', duration: duration+'s',
    preAllocatedVUs: rate > 100 ? 140 : 30, maxVUs: 450, gracefulStop: '10s'
  } },
};

// Stable sequence across modes, independent of how k6 assigns VUs.
export default function () {
  const i = exec.scenario.iterationInTest;
  let h = (i + 1) | 0;
  h = Math.imul(h ^ (h >>> 16), 0x7feb352d);
  h = Math.imul(h ^ (h >>> 15), 0x846ca68b);
  const id = 1 + (((h ^ (h >>> 16)) >>> 0) % ids);
  const r = http.get(base + '/products/' + id,
    {tags: { name: 'GET /products/{id}' },timeout: '5s'});
  check(r, {'200': res => res.status === 200});
}

export function handleSummary(data) {
  const metrics = data.metrics;
  const summary = {};
  for (const name of ['http_reqs','http_req_failed','http_req_duration','checks','dropped_iterations']) {
    summary[name] = metrics[name] ? metrics[name].values : {};
  }
  const out = {stdout: JSON.stringify(summary, null, 2) + '\n'};
  if (__ENV.RESULT) out[__ENV.RESULT] = JSON.stringify(data, null, 2);
  return out;
}
