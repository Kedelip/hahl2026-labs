// Capacity search: the rate grows linearly from 0 to MAX_RATE.
// The point where latency explodes or errors / dropped iterations appear is the capacity
// of the current configuration.
//
// Run:  k6 run k6/ramp_capacity.js
//       k6 run -e MAX_RATE=5000 -e DURATION=5m k6/ramp_capacity.js
import { PRE_VUS, MAX_VUS, request } from './common.js';

const MAX_RATE = Number(__ENV.MAX_RATE || 3000);
const DURATION = __ENV.DURATION || '3m';

export const options = {
  discardResponseBodies: true,
  scenarios: {
    ramp_capacity: {
      executor: 'ramping-arrival-rate',
      startRate: 0,
      timeUnit: '1s',
      preAllocatedVUs: PRE_VUS,
      maxVUs: MAX_VUS,
      stages: [{ target: MAX_RATE, duration: DURATION }],
    },
  },
  // No thresholds: this run is expected to overload the service.
};

export default request;
