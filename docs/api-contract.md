# Bazar.com - API Contract

## 1. Overview

Bazar.com consists of three microservices:

- Frontend Service: Receives client requests and communicates with the other services.
- Catalog Service: Stores book information and manages inventory.
- Order Service: Processes purchase requests and records orders.

The services communicate using REST APIs over HTTP.
Requests and responses use JSON.

## 2. Catalog Service

### 2.1 Search Books

Method: GET

Endpoint: /books?topic={topic}

Description:
Returns books matching the requested topic.

Success Response: 200 OK

Example:

{
  "books": [
    {
      "id": 1,
      "title": "RPCs for Noobs",
      "topic": "distributed systems",
      "price": 30.0,
      "quantity": 10
    }
  ]
}

If no books match the topic, the service returns:

{
  "books": []
}

### 2.2 Get Book Information

Method: GET

Endpoint: /books/{id}

Description:
Returns information about a specific book.

Success Response: 200 OK

Example:

{
  "id": 1,
  "title": "RPCs for Noobs",
  "topic": "distributed systems",
  "price": 30.0,
  "quantity": 10
}

Error Response: 404 Not Found

{
  "error": "Book not found"
}

### 2.3 Update Book Information

Method: PATCH

Endpoint: /books/{id}

Description:
Updates the price or available quantity of a book.

Example Request:

{
  "price": 35.0,
  "quantity": 8
}

Success Response: 200 OK

Error Responses:
- 400 Bad Request: Invalid price or quantity.
- 404 Not Found: Book does not exist.

### 2.4 Purchase Inventory Operation

Method: POST

Endpoint: /books/{id}/reserve

Description:
Atomically decreases the available quantity by one when stock is available.

Success Response: 200 OK

{
  "book_id": 1,
  "status": "reserved",
  "remaining_quantity": 9
}

Error Responses:
- 404 Not Found: Book does not exist.
- 409 Conflict: Book is out of stock.

The inventory update must be atomic to prevent overselling during concurrent requests.

## 3. Order Service

### 3.1 Purchase a Book

Method: POST

Endpoint: /orders

Description:
Processes a purchase request for one copy of a book.

Example Request:

{
  "book_id": 1
}

Success Response: 201 Created

{
  "order_id": 1,
  "book_id": 1,
  "status": "completed"
}

Error Responses:
- 400 Bad Request: Invalid book ID.
- 404 Not Found: Book does not exist.
- 409 Conflict: Book is out of stock.
- 503 Service Unavailable: Catalog Service is unavailable.

### 3.2 Purchase Workflow

1. The Order Service receives a purchase request.
2. The Order Service requests an atomic inventory decrement
   from the Catalog Service.
3. If the book is out of stock, the purchase is rejected.
4. If the inventory decrement succeeds, the Order Service
   records the purchase in persistent storage.
5. The Order Service returns the purchase result.

### 3.3 Consistency Considerations

Inventory updates must be atomic.

If inventory is decremented but order recording fails,
the system must handle the inconsistency.

A recovery or compensation mechanism will be defined
during implementation.

## 4. Frontend Service

The Frontend Service is the entry point for client requests.

### 4.1 Search Books

Method: GET

Endpoint: /search?topic={topic}

Description:
Forwards the search request to the Catalog Service
and returns the matching books.

### 4.2 Get Book Information

Method: GET

Endpoint: /info/{id}

Description:
Retrieves information about a book from the Catalog Service.

### 4.3 Purchase a Book

Method: POST

Endpoint: /purchase

Example Request:

{
  "book_id": 1
}

Description:
Forwards the purchase request to the Order Service
and returns the purchase result.

### 4.4 Service Communication

Client -> Frontend Service
Frontend Service -> Catalog Service (search and info)
Frontend Service -> Order Service (purchase)
Order Service -> Catalog Service (inventory operations)