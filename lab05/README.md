# Lab 05 - Order saga with Kafka

Four Python processes exchange JSON commands and events over Apache Kafka 3.9 in KRaft mode. Each service owns a separate SQLite database and Docker volume. One BOOK costs 1,250 cents. The stock starts at 10,000 units. The payment ledger simulates a charge inside a local transaction.

## Run

From this directory with Docker Compose and Python 3.10+ on the host, run the following commands. The four services use the same image.

```powershell
docker compose build order-service
docker compose up -d --no-build
docker compose ps -a
python -m unittest -v
python run_lab.py
docker compose stop
```

See [the Windows guide](GUIDE_lab05.md) for the ten tests, manual crash reproduction and evidence collection. Use a single replica per service and do not place manual orders while the test runner is measuring stock.

## Results from 20 December 2026

All seven unit tests and ten Kafka integration scenarios passed. In run `f566195497`, seven orders completed and three were cancelled. Each completed order consumed two units. Stock fell from 10,000 to 9,986 and the ledger recorded seven debits totalling 17,500 cents. All four consumer groups had zero lag at the final check.

The runner pauses workers at specific transaction boundaries so that repeated tests interrupt the same operation. Four manual experiments then used fresh order IDs on the same volumes. The stock values below are specific to that sequence.

| Manual experiment | While the service was down | After restart |
|---|---|---|
| Payment stopped during reservation | Order pending, payment group lag 1 | Order completed, one debit, lag 0, stock 9,984 |
| Payment stopped before charge commit | Zero committed debits | One debit, order completed, stock 9,982 |
| Payment stopped after charge commit | One debit, success event awaiting publication | Event sent, duplicate command ignored, one debit, stock 9,980 |
| Inventory stopped during compensation | Two units reserved, stock 9,978, saga compensating | Stock restored to 9,980, order cancelled, zero debits |

The two payment crashes produced the same final balance through different recovery steps. Before commit, the service had to process the charge again. After commit, the saved debit remained valid and the service published the pending success event.

## Topics and storage

Each topic has three partitions and one replica. Keys are order IDs. Each client consumes its own destination topic in a dedicated group. The services use Kafka exclusively for business messages. HTTP is for order entry, diagnostics and controlled test pauses.

| Process | Local port | Kafka topic | Owned data |
|---|---|---|---|
| order-service | 8050 | lab05.order-service | Orders, status and cancellation reason |
| orchestrator | 8051 | lab05.orchestrator | Saga state and transition history |
| inventory-service | 8052 | lab05.inventory-service | Stock and reservations |
| payment-service | 8053 | lab05.payment-service | Payment decisions and debit ledger |

## State transitions

| Current state | Event | Next state | Command |
|---|---|---|---|
| New | order.created | STARTED | Reserve |
| STARTED | inventory.reserved | RESERVED | Charge |
| STARTED | inventory.rejected | CANCELLED | Cancel with OUT_OF_STOCK |
| RESERVED | payment.succeeded | COMPLETED | Complete |
| RESERVED | payment.failed | COMPENSATING | Release |
| COMPENSATING | inventory.released | CANCELLED | Cancel with PAYMENT_FAILED |

Terminal states ignore further signals. The saga interprets an outage as an unknown outcome and waits for recovery. A declared payment failure triggers compensation. Completed orders keep the stock deduction.

## Manual order

Start the stack first. With the automated tests idle, send this PowerShell request. Set decline to true with a new ID to test compensation.

```powershell
Invoke-RestMethod -Method Post -Uri http://localhost:8050/orders -ContentType application/json -Body '{"order_id":"example-1","qty":2,"decline":false}'
```

```powershell
Invoke-RestMethod http://localhost:8050/orders/example-1
```

A new request returns HTTP 202. Repeating the same ID and details returns the existing order. Conflicting details return 409. GET /state/{order_id} on each service runs read-only SQL queries against its database. See app/model.py for the queries.

## Recovery

Each input ID, business change, history entry and outgoing message is committed in one local transaction before the Kafka input offset is committed. A publisher sends pending outbox rows and marks them sent only after acknowledgement. A crash can cause redelivery. The inbox deduplicates message IDs and database keys prevent a second debit or reservation per order. An unsupported transition records IGNORED. This protocol permits duplicate deliveries.

The local lab has one broker and one worker per role. Recovery requires restarting a stopped service. A permanent outage leaves pending work. A real external payment provider would need its own idempotency key and reconciliation for ambiguous responses. Test controls are loopback-published and enabled for the lab. Set LAB_TESTING=0 before starting the stack to disable /test/barrier outside the failure tests.

