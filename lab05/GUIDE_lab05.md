# Lab 05 - Windows walkthrough

The goal is to create an order through Kafka and prove what happens when each service stops at a particular point. Payments use a local test ledger. No cards, API keys, Python packages on the host or .env file are needed.

## 1. Open the project

Start Docker Desktop in Linux container mode. Open PowerShell in the root of your local `hahl2026-labs` repository and enter the lab directory.

```powershell
Set-Location -LiteralPath .\lab05
```

If you are already in `lab05`, skip this step. Run the remaining commands from the directory containing `docker-compose.yml`. Use Python 3.10 or later. Run each block separately.

## 2. Start the stack

Check Docker is available.

```powershell
docker info --format '{{.ServerVersion}}'
```

Check the project configuration. A successful check prints no errors.

```powershell
docker compose config --quiet
```

Build the shared Python image once.

```powershell
docker compose build order-service
```

Start the broker, initialization jobs and four services.

```powershell
docker compose up -d --no-build
```

Check the status after the initial startup.

```powershell
docker compose ps -a
```

Kafka and all four services should become healthy. storage-init sets volume ownership and kafka-init creates the topics. Both should finish with Exited (0). The app ports are 8050 through 8053 on localhost.

**Evidence 1.** Keep this output or take a screenshot. The runner also records the container list.

## 3. Run the tests

Run the seven unit tests.

```powershell
python -m unittest -v
```

Run the real Kafka suite. Leave this PowerShell window open until it finishes. Avoid placing other orders during the run because each case checks the stock balance.

```powershell
python run_lab.py
```

The first line must say Transport: kafka. The script runs ten scenarios and deliberately kills and restarts only the selected Lab 05 application containers. A pause before a kill ensures that the failure lands on the named step. Kafka may take several seconds to reassign a consumer after a restart. No manual timing is required.

| Case | Expected evidence |
|---|---|
| happy | Order completed, two units reserved, one debit. Repeated request returns the same order. Conflicting request returns HTTP 409. |
| out-of-stock | Order cancelled with OUT_OF_STOCK. No payment or release. |
| declined | Order cancelled with PAYMENT_FAILED only after one stock release. |
| payment-down-during-reserve | Payment stops before inventory commits. Charge is queued and order stays pending until payment returns. |
| crash-during-charge | The open payment transaction rolls back. A retry records one debit. |
| crash-after-charge | The debit and success event survive the restart. The repeated charge command has no second effect. |
| duplicate-payment-event | A crash between publishing and marking the event as sent causes a repeat delivery. There is only one Complete command. |
| inventory-during-release | The saga waits in COMPENSATING. Restart releases stock once before cancellation. |
| orchestrator-after-reserve | The pending Charge command survives the orchestrator crash. |
| order-before-completion | The order remains pending until the interrupted Complete command is processed again. |

**Evidence 2.** Save the final PASS lines or take a screenshot. The expected last line is PASSED 10 scenarios using kafka. The script prints the full path of a ZIP in the evidence directory. Keep that ZIP for the report. It contains summary.json, timeline.jsonl, containers.txt, topics.txt, offsets.txt and services.log. The timeline includes UTC times, service kills, restarts and SQL results from separate database connections. Do not include an unrelated .env file or any passwords.

Open the evidence folder.

```powershell
Invoke-Item .\evidence
```

## 4. Check a database result

Load the most recent Kafka summary.

```powershell
$run = Get-ChildItem .\evidence -Directory -Filter 'kafka-*' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
```

```powershell
$summary = Get-Content (Join-Path $run.FullName 'summary.json') -Raw | ConvertFrom-Json
```

Compare outcomes, release counts and charges.

```powershell
$summary.results | Format-Table case,status,reason,stock_before,stock_after,charges,released -AutoSize
```

Select the declined order.

```powershell
$id = ($summary.results | Where-Object case -eq 'declined').order_id
```

Inspect the saga history. Check that the release command appears before cancellation.

```powershell
(Invoke-RestMethod "http://localhost:8051/state/$id").history | Format-Table at,signal,state,action -AutoSize
```

Read the payment and inventory rows.

```powershell
Invoke-RestMethod "http://localhost:8053/state/$id" | ConvertTo-Json -Depth 6
```

```powershell
Invoke-RestMethod "http://localhost:8052/state/$id" | ConvertTo-Json -Depth 6
```

**Evidence 3.** For the declined order expect FAILED, an empty charges list and RELEASED. Those same rows are already in timeline.jsonl.

## 5. Reproduce a payment crash manually

The automated runner uses the same pause points as the manual experiments. Wait until it finishes. Use a fresh order ID each time. This example stops payment immediately after the debit commits. Use `Charge.before_commit` instead to test the rollback case.

```powershell
$id = 'charge-' + [guid]::NewGuid().ToString('N')
$point = 'Charge.after_commit'
$pause = @{order_id=$id; point=$point} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8053/test/barrier -ContentType application/json -Body $pause
```

Submit the order, then check the payment worker. The pause lasts up to 150 seconds. If the waiting field is empty, repeat the health check. Only kill the container if the order ID and pause point match.

```powershell
$body = @{order_id=$id; qty=2} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8050/orders -ContentType application/json -Body $body
Start-Sleep -Seconds 2
Invoke-RestMethod http://127.0.0.1:8053/health
```

```powershell
docker kill lab05-payment-service-1
```

Read a temporary copy of the stopped database, including its SQLite journal files. The original volume is mounted read-only. Expect one debit after commit and zero before commit.

```powershell
docker run --rm --network none --volumes-from lab05-payment-service-1:ro lab05-saga:local python -c "import shutil,sqlite3,sys; shutil.copytree('/data','/tmp/check'); db=sqlite3.connect('/tmp/check/state.db'); print(db.execute('SELECT COUNT(*) FROM charges WHERE order_id=?',(sys.argv[1],)).fetchone()[0])" $id
```

Restart payment. Allow time for Kafka to reassign the partitions, then inspect the order and ledger. Both cases should finish with one charge of 2,500 cents. In the after-commit case, look for a DUPLICATE entry in payment history.

```powershell
docker start lab05-payment-service-1
Start-Sleep -Seconds 15
Invoke-RestMethod "http://127.0.0.1:8050/orders/$id"
Invoke-RestMethod "http://127.0.0.1:8053/state/$id" | ConvertTo-Json -Depth 6
```

## 6. Finish

After saving the evidence, stop the stack. This keeps the named volumes.

```powershell
docker compose -p lab05 stop
```

## If something fails

Keep the output and the evidence directory. Diagnose a startup problem with the following command.

```powershell
docker compose logs --tail 60 storage-init kafka kafka-init order-service orchestrator inventory-service payment-service
```

If you interrupted the suite, restart the application processes before trying again. A restart clears the in-memory test barriers.

```powershell
docker compose restart order-service orchestrator inventory-service payment-service
```

Rerun an individual case using its name from the table.

```powershell
python run_lab.py --case crash-after-charge
```

Every run uses fresh order IDs. A complete passing run reserves 14 units in total. Inventory persists on the Docker volume. The separate offline check below uses temporary databases and a file-backed test journal. It does not test Kafka.

```powershell
python run_lab.py --local
```

