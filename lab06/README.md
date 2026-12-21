# Lab 06 - Redis caching for a product catalog

`GET /products/{id}` returns JSON with the product ID, name and price in cents. There are 100,000 PostgreSQL products. A database load calls pg_sleep for 100 ms by default. Redis contains only derived values. Its failure sends requests to PostgreSQL. All host ports bind to loopback.

| Service | Address |
|---|---|
| Catalog example | http://127.0.0.1:8060/products/1 |
| Settings and counters | http://127.0.0.1:8060/stats |
| Grafana | http://localhost:3060 |
| Prometheus | http://localhost:9060 |

## Running on Windows

Use Docker Desktop with Linux containers, Docker Compose v2, k6 and PowerShell. Python 3.10+ on the host is only needed for the offline tests. The container installs the Python dependencies. Run each command from this project's root. If another project uses the same ports, stop it first.

The PowerShell helper reads the test matrix in `cases.json`. It never runs the entire matrix on its own. Run `.\lab.ps1 plan` to see the cases. For the first case, run these commands separately.

```powershell
.\lab.ps1 prepare 6a -Build
docker compose ps -a
.\lab.ps1 run
.\lab.ps1 collect
```

Replace 6a with the next case number and omit `-Build` unless the image changed. Wait about 10 seconds after preparation for Prometheus to record an idle baseline. Check the service with `.\lab.ps1 status`. A status check does not change the workload. Use a new preparation after any manual traffic. If PowerShell blocks scripts, review the script and use a session that permits local scripts under your machine's policy.

Each preparation uses a new run ID, saved in the ignored file `.run.env`. The current stack can be inspected with `docker compose ps -a`. Use the helper for changes so that Compose applies the current settings. Use `.\lab.ps1 stop` after the final collection to preserve named volumes.

### Evidence

Keep the terminal summary and a screenshot of Grafana using the actual start and end times. The default rolling window can hide the start. In `evidence/<run-id>/`, config.json contains the workload, k6.json contains client metrics, end.json captures state just after traffic, and each collection records a new JSON sample, SQL output, service logs and container status. Check dropped iterations, actual throughput, failures and percentile values. Keep raw logs private. Git excludes local evidence and environment files.

If a run is interrupted, inspect the stack and prepare a fresh case. If PowerShell was closed and left a running marker in that run's evidence folder, confirm that k6 has stopped before removing only that marker.

## Manual test matrix

| Case | Mode | RPS | Seconds | ID range | TTL (s) | Jitter | Single-flight |
|---|---|---:|---:|---:|---:|---:|---|
| 6a | aside | 40 | 120 | 100,000 | 120 | 0 | off |
| 6b | through | 40 | 120 | 100,000 | 120 | 0 | off |
| 7a | aside | 40 | 120 | 200 | 120 | 0 | off |
| 7b | through | 40 | 120 | 200 | 120 | 0 | off |
| 8 | aside | 400 | 300 | 200 | 5 | 0 | off |
| 9 | aside | 400 | 300 | 200 | 5 | 30% | off |
| 10 | aside | 400 | 120 | 200 | 5 | 0 | off |
| 11 | aside | 400 | 120 | 200 | 5 | 0 | on |
| 12 | through | 400 | 300 | 200 | 5 | 30% | on |

### Case 12 only

1. Prepare case 12 in window A. Open window B in the same project.
2. Run `.\lab.ps1 fault` in B and wait for the armed message. Run `.\lab.ps1 run` in A. The fault command waits for the first GET, then kills this project's Redis at about 120 seconds. The helper records snapshots just before and after the kill.
3. In B, wait about 30 seconds after the kill and run `.\lab.ps1 restore`. Check the Redis error rate and the increase in database load. The cold cache needs to refill.
4. After the five-minute run, collect the evidence. Show the complete outage window on Grafana. Capture throughput, p95/p99, concurrent DB work and cache hit fraction.

## Interpreting results

The ID sequence is reproducible and samples with replacement. A 100,000-ID pool at 40 RPS for 120 seconds generates about 4,800 requests. Cache-aside puts miss handling in the endpoint. Cache-through is implemented as read-through in a cache component. Both use the same lookup, loader and TTL policy so the modes can have similar costs.

The fill TTL is uniformly randomized over TTL times (1 plus or minus jitter). Case 9 changes only jitter. Cases 10 and 11 use zero jitter to isolate single-flight. That feature groups overlapping loads for one missing key within a single catalog process. The number of joined requests measures coalescing. A Redis access failure is counted separately and treated as a miss for fallback.

The service observes Redis read and write counts, database load time including pool wait, endpoint latency and failures. The 10-second Grafana rates smooth short peaks. Use k6 for end-to-end percentiles over the full run. Compare hit fraction, database reads per client request and peak concurrency.

To customize the experiments, edit a case's ttl, jitter (fraction), single (0 or 1), delay_ms or mode in cases.json before preparing it. The application environment variables are TTL, JITTER, SINGLE_FLIGHT, DB_DELAY_MS and MODE. Run `python -m unittest -v` for offline cache tests. The live experiments require Docker and k6.
