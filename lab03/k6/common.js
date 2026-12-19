// Shared settings for all scenarios. Every value can be overridden with `-e NAME=value`.
import http from 'k6/http';
import { check } from 'k6';

export const BASE_URL = __ENV.BASE_URL || 'http://localhost:8080';
export const TARGET_PATH = __ENV.TARGET_PATH || '/api/v1/hello';
export const RATE = Number(__ENV.RATE || 1600);            // target requests per second
export const PRE_VUS = Number(__ENV.PRE_VUS || 500);       // virtual users allocated up front
export const MAX_VUS = Number(__ENV.MAX_VUS || 3000);      // upper bound for virtual users

export const thresholds = {
  http_req_failed: ['rate<0.01'],                 // less than 1% errors
  http_req_duration: ['p(95)<500', 'p(99)<1000'], // latency in milliseconds
  dropped_iterations: ['count<100'],              // k6 could not start a request on time
};

export function request() {
  const res = http.get(`${BASE_URL}${TARGET_PATH}`, { timeout: '5s' });
  check(res, { 'status is 200': (r) => r.status === 200 });
}
