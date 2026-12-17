# Bazar.com

A distributed online bookstore developed for the **Distributed and Operating Systems (DOS)** course — Fall 2026.

## Project Overview

Bazar.com is a two-tier distributed bookstore implemented using Python, Flask, SQLite, and REST APIs.

Lab 1 introduced three independent microservices: Frontend, Catalog, and Order.

Lab 2 extends the system with:

- Seven books across two topics.
- Two Catalog instances.
- Two Order instances.
- Frontend load balancing.
- Thread-safe in-memory caching.
- Server-push cache invalidation.
- Database replication and synchronization.
- Duplicate request protection.
- Automated testing and performance evaluation.

The original Lab 1 implementation is available through the `lab1-final` Git tag.

## System Architecture

The system consists of five independently running service instances.

| Service | Host Port | Responsibility |
|---|---:|---|
| Frontend | 5000 | Request routing, load balancing and caching |
| Catalog Primary | 5001 | Authoritative book and inventory updates |
| Catalog Replica | 5003 | Replicated catalog data and read requests |
| Order Primary | 5002 | Purchase processing and coordinated order writes |
| Order Replica | 5004 | Purchase processing and replicated order data |

```mermaid
flowchart TD
    Client --> F["Frontend :5000"]
    F --- Cache["In-memory Cache"]
    F --> CP["Catalog Primary :5001"]
    F --> CR["Catalog Replica :5003"]
    F --> OP["Order Primary :5002"]
    F --> OR["Order Replica :5004"]

    OP --> CP
    OR --> CP

    CP -->|"Catalog synchronization"| CR
    OP -->|"Order synchronization"| OR
    OR -->|"Coordinated writes"| OP
    CP -->|"Cache invalidation"| F
```

All service communication uses HTTP REST APIs and JSON.

Each backend instance maintains a separate SQLite database with persistent Docker volumes.

## Distributed System Features

### Catalog Replication

The primary Catalog coordinates price changes and inventory updates.

Before changing the database, the primary prevents the replica from serving potentially stale data. After the transaction, it synchronizes the replica using REST requests.

Direct inventory writes to the replica are rejected.

### Order Replication

Both Order instances process purchase requests.

Request IDs determine which worker owns a purchase. Database writes are coordinated through the primary Order instance and synchronized with the replica.

This design prevents duplicate orders and supports retrying requests using the same request ID.

### Load Balancing

The Frontend distributes requests using:

- **Round Robin:** Alternates Catalog read requests between the primary and replica.
- **Request ID Affinity:** Routes each purchase to a stable Order worker.
- **Read Fallback:** Tries the other Catalog instance if the selected instance is unavailable.

Automatic primary promotion and write failover are not implemented.

### Frontend Caching

Individual book information is stored in a thread-safe in-memory cache.

- Cache HIT: Return cached book information.
- Cache MISS: Retrieve information from a Catalog instance.
- Cache BYPASS: Access Catalog directly when caching is disabled or temporarily blocked.

Search results and purchase responses are not cached.

### Cache Consistency

The Catalog sends an invalidation request to the Frontend before changing a book's price or inventory.

Cache entries cannot be repopulated with an outdated result from an overlapping read.

After the update, subsequent lookups retrieve current book information.

## Technology Stack

- Python 3.12
- Flask
- SQLite
- HTML, CSS and JavaScript
- HTTP REST APIs
- Docker and Docker Compose
- Git and GitHub

## Project Structure

```text
bazar-com/
├── services/
│   ├── frontend/
│   │   ├── app.py
│   │   ├── book_cache.py
│   │   ├── static/
│   │   └── templates/
│   ├── catalog/
│   │   ├── app.py
│   │   ├── database.py
│   │   └── replication.py
│   └── order/
│       ├── app.py
│       ├── database.py
│       └── replication.py
├── tests/
├── docs/
├── docker-compose.yml
├── docker-compose.demo.yml
├── requirements.txt
└── README.md
```

## Book Catalog

| ID | Book Title | Topic |
|---|---|---|
| 1 | How to get a good grade in DOS in 40 minutes a day | distributed systems |
| 2 | RPCs for Noobs | distributed systems |
| 3 | Xen and the Art of Surviving Undergraduate School | undergraduate school |
| 4 | Cooking for the Impatient Undergrad | undergraduate school |
| 5 | How to finish Project 3 on time | distributed systems |
| 6 | Why theory classes are so hard. | undergraduate school |
| 7 | Spring in the Pioneer Valley | undergraduate school |

Each book initially has ten copies in a fresh database.

## Running the Project

### Prerequisites

- Docker Engine or Docker Desktop
- Docker Compose
- Python 3.12 for local testing

### Start the Services

From the repository root:

```bash
docker compose up -d --build
```

Check the running containers:

```bash
docker compose ps
```

### Service URLs

| Service | URL |
|---|---|
| Bookstore GUI | http://localhost:5000 |
| Monitoring Dashboard | http://localhost:5000/dashboard |
| Catalog Primary | http://localhost:5001 |
| Catalog Replica | http://localhost:5003 |
| Order Primary | http://localhost:5002 |
| Order Replica | http://localhost:5004 |

Allow the replica synchronization and cache registration processes to complete before performing experiments.

```bash
curl http://localhost:5003/internal/replica/status
curl http://localhost:5004/internal/replica/status
curl http://localhost:5000/api/cache/stats
```

The replicas should report `ready: true`.

Caching is enabled by default in Docker Compose.

### Stop the Services

```bash
docker compose down
```

Docker named volumes preserve inventory and order records.

Do not add `--volumes` unless you intentionally want to delete the corresponding databases.

The default configuration and replication tokens are intended for local educational use, not public production deployment.

## REST API Examples

### Search by Topic

```bash
curl "http://localhost:5000/search/distributed%20systems"
```

### Retrieve All Books

```bash
curl http://localhost:5000/books
```

### Get Book Information

```bash
curl -i http://localhost:5000/info/2
```

The response includes an `X-Cache` header describing the cache behavior.

### Purchase a Book

```bash
curl -i -X POST http://localhost:5000/purchase \
  -H "Content-Type: application/json" \
  -d '{
    "request_id": "example-purchase-001",
    "book_id": 2,
    "quantity": 1
  }'
```

Use a new request ID for each new purchase.

Retry an uncertain purchase with its original request ID to avoid duplicate inventory deductions.

### Update Book Price or Quantity

Send updates to the Catalog primary:

```bash
curl -X PATCH http://localhost:5001/books/2 \
  -H "Content-Type: application/json" \
  -d '{"price":35.0,"quantity":10}'
```

Purchase and update operations modify persistent data.

### Observe Catalog Load Balancing

```bash
for i in {1..6}; do
    curl -fsS -D - -o /dev/null \
      "http://localhost:5000/books" \
      | grep -i "X-Catalog-Worker"
done
```

With both Catalog instances ready, requests alternate between primary and replica.

### Cache Statistics

```bash
curl http://localhost:5000/api/cache/stats
```

The statistics include:

- Cache hits and misses.
- Cache invalidations.
- Cache bypasses.
- Number of cached entries.
- Overall cache hit rate.

## Purchase Processing

1. The Frontend selects the Order worker.
2. Order validates the purchase and request ID.
3. A pending order is recorded through the primary.
4. Catalog atomically reserves the requested quantity.
5. Cache invalidation and Catalog synchronization are performed.
6. Order updates the purchase status and synchronizes order records.
7. The client receives the result.

SQLite transactions protect inventory from negative quantities and duplicate reservations.

Communication failures can leave an operation's result unknown. Retrying with the same request ID allows recovery without creating another purchase.

## Testing

Create a virtual environment and install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Run the complete test suite:

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```

### Test Coverage

| Component | Tests |
|---|---:|
| Catalog | 9 |
| Frontend | 10 |
| Order | 8 |
| Catalog Replication | 9 |
| Order Replication | 9 |
| Cache and Cache Consistency | 8 |
| Load Balancing | 8 |
| Total | 61 |

The latest verified test run passed all 61 automated tests.

## Performance Evaluation

Performance was evaluated with caching enabled and disabled using separate Docker environments.

Each experiment included:

- 140 measured repeated book lookups.
- 28 successful purchases.
- 7 price updates.
- Initial cache warm-up.
- Post-write consistency checks.

### Measured Average Latency

| Operation | Cache OFF | Cache ON |
|---|---:|---:|
| Cold lookup | 16.223 ms | 13.755 ms |
| Book lookup | 8.875 ms | 5.970 ms |
| Purchase | 217.208 ms | 182.759 ms |
| Lookup after purchase | 13.288 ms | 9.471 ms |
| Price update | 41.701 ms | 65.711 ms |
| Lookup after price update | 7.204 ms | 10.209 ms |

Repeated book lookup latency was reduced by approximately 32.7%.

The cache-enabled experiment achieved:

- 100% cache hits during the repeated lookup phase.
- 81.25% overall cache hit rate.
- 35 cache invalidations.
- Successful consistency checks.
- 14 purchases processed by each Order worker.

These results represent one measured run per configuration on a single Docker host.

![Book lookup performance](docs/lab2-performance-lookups.svg)

![Purchase and update performance](docs/lab2-performance-writes.svg)

### Reproduce the Performance Experiments

Stop the main application without deleting its databases:

```bash
docker compose -p bazar-com down
```

Use a fresh, isolated Compose project for each experiment. The benchmark modifies prices and stock and requires an initial quantity of ten copies for every book.

#### Cache Disabled

```bash
CACHE_ENABLED=false CATALOG_CACHE_URL="" \
docker compose -p bazar-benchmark-off up -d --build
```

After the replicas are ready:

```bash
python tests/performance_benchmark.py --mode off
```

Stop the benchmark environment:

```bash
docker compose -p bazar-benchmark-off down
```

#### Cache Enabled

```bash
CACHE_ENABLED=true CATALOG_CACHE_URL="http://frontend:5000" \
docker compose -p bazar-benchmark-on up -d --build
```

After the replicas and cache are ready:

```bash
python tests/performance_benchmark.py --mode on
```

Generate the comparison report and charts:

```bash
python tests/performance_report.py
```

These scripts replace the corresponding previous performance output files.

Stop the experiment and restore the main application:

```bash
docker compose -p bazar-benchmark-on down
docker compose -p bazar-com up -d --build
```

For additional experiments, use fresh benchmark project names or reset only the isolated benchmark databases. Never delete the main application volumes accidentally.

## Concurrency Demo

The original Lab 1 concurrency demo verifies that simultaneous purchases cannot cause overselling.

It uses a separate Docker Compose configuration and independent database volumes.

```bash
docker compose -p bazar-demo \
  -f docker-compose.demo.yml up -d --build
```

Verify the initial stock of ten copies:

```bash
curl http://localhost:5100/info/1
```

Run the demo:

```bash
python tests/concurrency_demo.py
```

The recorded successful Lab 1 execution produced:

- Total requests: 50
- Successful purchases: 10
- Rejected purchases: 40
- Other errors: 0
- Final stock: 0

To reset only the isolated concurrency demo:

```bash
docker compose -p bazar-demo \
  -f docker-compose.demo.yml down --volumes
```

## Logging

View purchase logs from both Order workers:

```bash
docker compose logs order order-replica
```

View Catalog and replication logs:

```bash
docker compose logs catalog catalog-replica
```

## Known Limitations and Future Improvements

- Primary instances remain responsible for coordinating database writes.
- Automatic leader election and primary failover are not implemented.
- Synchronous replication and invalidation introduce communication overhead.
- SQLite limits write scalability.
- Background recovery and persistent request queues could improve availability.
- More benchmark repetitions and multi-host deployment would provide stronger performance evidence.

## Documentation

### Lab 2

- [Performance evaluation](docs/lab2-performance.md)
- [Cache OFF measurements](docs/lab2-performance-off.json)
- [Cache ON measurements](docs/lab2-performance-on.json)
- [Lookup performance chart](docs/lab2-performance-lookups.svg)
- [Write performance chart](docs/lab2-performance-writes.svg)
- [Lab 2 system design report](docs/lab2report.pdf)

### Lab 1

- [API contract](docs/api-contract.md)
- [Original system design report](docs/design-report.pdf)
- [Client execution output](docs/client-output.txt)
- [Order execution output](docs/order-output.txt)
- [Concurrency demo output](docs/concurrency-demo-output.txt)

## Development Workflow

The project uses Git and GitHub for version control, feature development, and integration through pull requests.

## Course

**Distributed and Operating Systems — Fall 2026**