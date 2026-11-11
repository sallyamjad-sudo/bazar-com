
# Bazar.com — API Contract

## 1. Overview

Bazar.com is a two-tier online bookstore consisting of three independent microservices:

- **Frontend Service:** Port 5000
- **Catalog Service:** Port 5001
- **Order Service:** Port 5002

Services communicate using HTTP REST APIs and JSON.

The Frontend Service handles client requests. The Catalog Service manages book information and inventory. The Order Service processes purchases and maintains persistent order records.

## 2. Catalog Service

Base URL: `http://localhost:5001`

### 2.1 Search Books

**Method:** GET

**Endpoints:**
- `/search/{topic}`
- `/books?topic={topic}`
- `/books` — returns all books

Example:

```http
GET /search/distributed%20systems
```

**Success:** `200 OK`

```json
{
  "books": [
    {
      "id": 1,
      "title": "How to get a good grade in DOS in 40 minutes a day",
      "topic": "distributed systems",
      "price": 40.0,
      "quantity": 9
    },
    {
      "id": 2,
      "title": "RPCs for Noobs",
      "topic": "distributed systems",
      "price": 35.0,
      "quantity": 1
    }
  ]
}
```

The returned quantities reflect the current inventory and may change after purchases or updates.

If no books match, the response contains an empty `books` array.

### 2.2 Get Book Information

**Method:** GET

**Endpoints:**
- `/info/{book_id}`
- `/books/{book_id}`

Example:

```http
GET /info/2
```

**Success:** `200 OK`

```json
{
  "id": 2,
  "title": "RPCs for Noobs",
  "topic": "distributed systems",
  "price": 35.0,
  "quantity": 1
}
```

**Error:** `404 Not Found`

```json
{
  "error": "Book not found"
}
```

### 2.3 Update Book Information

**Method:** PATCH

**Endpoint:** `/books/{book_id}`

Updates the book's price and/or available quantity.

Example request:

```json
{
  "price": 35.0,
  "quantity": 10
}
```

**Success:** `200 OK`, returning the updated book.

**Errors:**
- `400 Bad Request` — Invalid price, quantity, or JSON body
- `404 Not Found` — Book not found

Prices must be non-negative, and quantities must be non-negative integers.

### 2.4 Reserve Inventory

**Method:** POST

**Endpoint:** `/books/{book_id}/reserve`

Example request:

```json
{
  "request_id": "purchase-001",
  "quantity": 1
}
```

**Success:** `200 OK`

```json
{
  "book_id": 2,
  "status": "reserved",
  "remaining_quantity": 9
}
```

If the same reservation is repeated with the same `request_id` and matching book and quantity, the service returns `already_reserved` without deducting inventory again.

**Errors:**
- `400 Bad Request` — Invalid quantity or request identifier
- `404 Not Found` — Book not found
- `409 Conflict` — Insufficient stock or conflicting request identifier
- `500 Internal Server Error` — Database operation failed

The Catalog Service uses an SQLite transaction to protect inventory updates against concurrent purchases.

For compatibility, requests without a body reserve one copy without a request identifier.

## 3. Order Service

Base URL: `http://localhost:5002`

### 3.1 Purchase a Book

**Method:** POST

**Endpoints:**
- `/purchase/{book_id}`
- `/orders`

The `/purchase/{book_id}` endpoint supports purchasing one copy without providing a JSON body.

Example:

```http
POST /purchase/2
```

A unique request identifier is generated automatically when none is supplied.

The `/orders` endpoint accepts a JSON body containing the request identifier, book ID, and quantity.

Example:

```json
{
  "request_id": "purchase-002",
  "book_id": 2,
  "quantity": 1
}
```

**Success:** `200 OK`

Example response:

```json
{
  "message": "Order confirmed",
  "order": {
    "id": 8,
    "request_id": "purchase-002",
    "book_id": 2,
    "quantity": 1,
    "total_price": 35.0,
    "status": "confirmed",
    "created_at": "2026-11-11 18:08:59"
  }
}
```

The Order ID, request identifier, timestamp, and price depend on the actual transaction.

**Errors:**
- `400 Bad Request` — Invalid request data
- `404 Not Found` — Book not found
- `409 Conflict` — Insufficient stock or conflicting request identifier
- `503 Service Unavailable` — Service unavailable or purchase result uncertain

### 3.2 Purchase Workflow

1. Validate the purchase request.
2. Check whether the request identifier already exists.
3. Retrieve the selected book from Catalog.
4. Create an order with `pending` status.
5. Request an atomic inventory reservation from Catalog.
6. Update the order to `confirmed` when reservation succeeds.
7. Mark the order `rejected` when the book is unavailable.
8. Return the purchase result to the client.

Order records are stored persistently using SQLite.

### 3.3 Concurrency and Recovery

The Order Service uses unique request identifiers to avoid creating duplicate orders.

The Catalog Service also records reservation identifiers, preventing a repeated request from deducting stock twice.

When the Catalog Service is unavailable or the reservation result is unknown, the order may remain `pending`. The client can retry using the same request identifier.

Recovery is supported through retries; it is not an automatic background process.

### 3.4 Purchase Logging

When an order is confirmed for the first time, the Order Service prints a log message such as:

```text
bought book RPCs for Noobs
```

Repeated requests for already confirmed orders do not produce another purchase log message.

## 4. Frontend Service

Base URL: `http://localhost:5000`

The Frontend Service forwards client requests to the appropriate backend microservice.

### 4.1 Search Books

**Method:** GET

**Endpoints:**
- `/search/{topic}`
- `/books?topic={topic}`
- `/books`

The Frontend forwards search requests to Catalog and returns the book results.

### 4.2 Get Book Information

**Method:** GET

**Endpoints:**
- `/info/{book_id}`
- `/books/{book_id}`

The Frontend retrieves the selected book from Catalog.

### 4.3 Purchase a Book

**Method:** POST

**Endpoint:** `/purchase`

Example request:

```json
{
  "request_id": "frontend-purchase-001",
  "book_id": 1,
  "quantity": 1
}
```

The Frontend forwards the request to the Order Service and returns its response and HTTP status.

### 4.4 Service Communication

```text
Client
  |
  v
Frontend Service (5000)
  |                  |
  v                  v
Catalog (5001)     Order (5002)
  ^                  |
  |__________________|
```

The Order Service communicates with Catalog to retrieve book details and reserve inventory.

## 5. Persistence and Deployment

Each microservice runs in its own Docker container.

Docker Compose manages service startup and internal networking.

The Catalog and Order Services store their data in separate SQLite databases, persisted through bind mounts.

The services can be accessed from the host using ports 5000, 5001, and 5002.

For deployment instructions and examples, see `README.md`.

For actual execution results, see `docs/client-output.txt` and `docs/order-output.txt`.
