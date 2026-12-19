// Long run: constant RATE requests per second for 10 minutes.
// Used to stop and start replicas while the load is running.
//
// Run:  k6 run k6/long_10m.js
//       k6 run -e RATE=1600 -e DURATION=10m k6/long_10m.js
import { RATE, PRE_VUS, MAX_VUS, thresholds, request } from './common.js';

const DURATION = __ENV.DURATION || '10m';

export const options = {
  discardResponseBodies: true,
  scenarios: {
    long_run: {
      executor: 'constant-arrival-rate',
      rate: RATE,
      timeUnit: '1s',
      duration: DURATION,
      preAllocatedVUs: PRE_VUS,
      maxVUs: MAX_VUS,
    },
  },
  thresholds,
};

export default request;
