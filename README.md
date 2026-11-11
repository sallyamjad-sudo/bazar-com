
# Bazar.com

A multi-tier online bookstore developed for the **Distributed and Operating Systems (DOS)** course — Fall 2026.

## Project Overview

Bazar.com is a distributed bookstore application built using a two-tier architecture with three independent microservices.

The system supports searching for books by topic, retrieving book information, updating catalog data, and purchasing books while maintaining persistent inventory and order records.

## System Architecture

The application consists of three services:

- **Frontend Service (Port 5000):** Receives client requests and forwards them to the appropriate backend service.
- **Catalog Service (Port 5001):** Manages the four books, their topics, prices, and available inventory.
- **Order Service (Port 5002):** Processes purchases, maintains order records, and communicates with Catalog to reserve stock.

Service communication:

```text
Client
  |
  v
Frontend Service (5000)
  |                |
  v                v
Catalog (5001)   Order (5002)
  ^                |
  |________________|
```

All services communicate using HTTP REST APIs and JSON.

## Technology Stack

- Python 3.12
- Flask
- SQLite
- REST APIs
- Docker and Docker Compose
- Git and GitHub

## Project Structure

```text
bazar-com/
├── services/
│   ├── frontend/
│   ├── catalog/
│   └── order/
├── tests/
├── docs/
├── data/
├── docker-compose.yml
├── requirements.txt
└── README.md
```

The `docs` directory contains the API contract, design report, and execution output.

## Book Catalog

The bookstore contains four books divided into two topics:

| ID | Book Title | Topic |
|---|---|---|
| 1 | How to get a good grade in DOS in 40 minutes a day | distributed systems |
| 2 | RPCs for Noobs | distributed systems |
| 3 | Xen and the Art of Surviving Undergraduate School | undergraduate school |
| 4 | Cooking for the Impatient Undergrad | undergraduate school |

## Running the Project

### Prerequisites

- Docker
- Docker Compose

### Start the Services

From the project root directory:

```bash
docker compose up -d --build
```

The three services will be available at:

| Service | URL |
|---|---|
| Frontend | http://localhost:5000 |
| Catalog | http://localhost:5001 |
| Order | http://localhost:5002 |

## REST API Examples

### Search Books by Topic

```bash
curl "http://localhost:5000/search/distributed%20systems"
```

### Get Book Information

```bash
curl http://localhost:5000/info/2
```

### Purchase a Book

```bash
curl -X POST http://localhost:5002/purchase/1
```

This creates an order and attempts to reserve one copy of the selected book.

### Update Book Price or Stock

```bash
curl -X PATCH http://localhost:5001/books/2 \
  -H "Content-Type: application/json" \
  -d '{"price":35.0,"quantity":10}'
```

## Purchase Processing

The Order Service creates a pending order and requests an atomic inventory reservation from Catalog.

- Successful reservations result in a confirmed order.
- Out-of-stock purchases are rejected.
- SQLite transactions protect inventory updates against concurrent requests.
- Request IDs prevent duplicate reservations during retries.

Order and catalog data are stored persistently using SQLite databases.

## Testing

Install Python dependencies in a virtual environment, then run:

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -p "test_*.py" -v
```

The project includes automated tests for Catalog, Frontend, and Order services.

## Logs

View purchase logs with:

```bash
docker compose logs order
```

A successful purchase produces a message such as:

```text
bought book RPCs for Noobs
```

## Documentation

- `docs/api-contract.md` — Service API documentation
- `docs/design-report.pdf` — System design and trade-offs
- `docs/client-output.txt` — Client execution output
- `docs/order-output.txt` — Order Service logs

## Development Workflow

The project uses Git and GitHub for version control. Changes are implemented on feature branches and integrated into `main` through pull requests.

## Course

**Distributed and Operating Systems — Fall 2026**


## Concurrency Demo

This demo verifies that Bazar.com prevents overselling when multiple customers purchase the same book simultaneously.

It uses three isolated Docker containers and separate SQLite volumes, without affecting the main application's data.

### Run the demo

From the project root:

```bash
docker compose -p bazar-demo -f docker-compose.demo.yml up -d --build
```

Verify that book 1 has an initial stock of 10:

```bash
curl http://localhost:5100/info/1
```

Run 50 concurrent purchase requests:

```bash
python3 tests/concurrency_demo.py
```

### Expected results

- Total requests: 50
- Successful purchases: 10
- Rejected purchases: 40
- Other errors: 0
- Final stock: 0
- Result: PASS - NO OVERSELLING!

The actual output from a successful run is available in `docs/concurrency-demo-output.txt`.

### Reset the demo

To reset the demo environment for another run:

```bash
docker compose -p bazar-demo -f docker-compose.demo.yml down --volumes
```

**Note:** This command removes only the isolated demo containers and volumes. Do not run `down --volumes` against the main application's Docker Compose configuration.
