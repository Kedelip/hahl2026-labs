// High load: ramps to RATE requests per second and holds it.
// Open model (arrival rate): requests are sent at a fixed rate regardless of how fast the service answers.
//
// Run:  k6 run k6/high_load.js
//       k6 run -e RATE=800 -e DURATION=1m k6/high_load.js
import { RATE, PRE_VUS, MAX_VUS, thresholds, request } from './common.js';

const RAMP = __ENV.RAMP || '30s';
const DURATION = __ENV.DURATION || '2m';

export const options = {
  discardResponseBodies: true,
  scenarios: {
    high_load: {
      executor: 'ramping-arrival-rate',
      startRate: Math.ceil(RATE / 10),
      timeUnit: '1s',
      preAllocatedVUs: PRE_VUS,
      maxVUs: MAX_VUS,
      stages: [
        { target: RATE, duration: RAMP },     // ramp-up
        { target: RATE, duration: DURATION }, // hold the target rate
      ],
    },
  },
  thresholds,
};

export default request;
