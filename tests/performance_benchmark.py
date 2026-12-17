import argparse
import hashlib
import json
import statistics
import time
import requests

from pathlib import Path
from collections import Counter


FRONTEND_URL = "http://localhost:5000"
CATALOG_URL = "http://localhost:5001"
REPLICA_URL = "http://localhost:5003"

BOOK_IDS = list(range(1, 8))
QUERY_COUNT = 140
PURCHASE_COUNT = 28

session = requests.Session()


def timed_request(method, url, **kwargs):
    start = time.perf_counter()

    response = session.request(
        method,
        url,
        timeout=60,
        **kwargs
    )

    elapsed = (time.perf_counter() - start) * 1000

    if response.status_code != 200:
        raise RuntimeError(
            f"{method} {url}: "
            f"HTTP {response.status_code} "
            f"{response.text}"
        )

    return response, elapsed


def get_book(book_id):
    response, elapsed = timed_request(
        "GET",
        f"{FRONTEND_URL}/info/{book_id}"
    )

    return (
        response.json(),
        elapsed,
        response.headers.get("X-Cache", "UNKNOWN"),
        response.headers.get("X-Catalog-Worker", "UNKNOWN")
    )


def summarize(values):
    return {
        "count": len(values),
        "average_ms": round(statistics.mean(values), 3),
        "median_ms": round(statistics.median(values), 3),
        "min_ms": round(min(values), 3),
        "max_ms": round(max(values), 3)
    }


def make_request_id(index):
    # Alternate between primary and replica Order workers
    expected_owner = index % 2

    for suffix in range(1000):
        request_id = f"benchmark-v1-{index}-{suffix}"

        digest = hashlib.sha256(
            request_id.encode("utf-8")
        ).digest()

        if digest[0] % 2 == expected_owner:
            return request_id

    raise RuntimeError("Unable to generate request ID")


def verify_cache_status(status, enabled, expected="MISS"):
    if enabled and status != expected:
        raise RuntimeError(
            f"Expected cache {expected}, received {status}"
        )

    if not enabled and status == "HIT":
        raise RuntimeError(
            "Cache HIT received while cache is disabled"
        )


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--mode",
        required=True,
        choices=["on", "off"]
    )

    args = parser.parse_args()
    cache_enabled = args.mode == "on"

    print("=" * 65)
    print("BAZAR.COM - LAB 2 PERFORMANCE BENCHMARK")
    print(f"Cache: {args.mode.upper()}")
    print("=" * 65)

    stats_response, _ = timed_request(
        "GET",
        f"{FRONTEND_URL}/api/cache/stats"
    )

    initial_stats = stats_response.json()

    assert initial_stats["enabled"] == cache_enabled

    if cache_enabled:
        assert initial_stats["ready"]

    catalog_status, _ = timed_request(
        "GET",
        f"{REPLICA_URL}/internal/replica/status"
    )

    assert catalog_status.json()["ready"]

    order_status, _ = timed_request(
        "GET",
        "http://localhost:5004/internal/replica/status"
    )

    assert order_status.json()["ready"]

    response, _ = timed_request(
        "GET",
        f"{CATALOG_URL}/books"
    )

    books = {
        book["id"]: book
        for book in response.json()["books"]
    }

    # Require a fresh, isolated benchmark database
    assert set(books) == set(BOOK_IDS)

    assert all(
        book["quantity"] == 10
        for book in books.values()
    ), "Benchmark requires fresh isolated databases."

    print("\nAll seven books are available.")
    print("Initial stock: 10 copies per book.")

    # Warm up the same seven books in both experiments
    cold_lookup_times = []

    for book_id in BOOK_IDS:
        book, elapsed, status, _ = get_book(book_id)

        assert book == books[book_id]

        verify_cache_status(
            status,
            cache_enabled,
            "MISS"
        )

        cold_lookup_times.append(elapsed)

    # Experiment 1: repeated book lookups
    query_times = []
    query_cache_statuses = Counter()
    catalog_workers = Counter()

    print("\nExperiment 1: Book lookup latency")

    for index in range(QUERY_COUNT):
        book_id = BOOK_IDS[index % len(BOOK_IDS)]

        book, elapsed, status, worker = get_book(book_id)

        assert book == books[book_id]

        verify_cache_status(
            status,
            cache_enabled,
            "HIT"
        )

        query_times.append(elapsed)
        query_cache_statuses[status] += 1
        catalog_workers[worker] += 1

    # Experiment 2: successful purchases
    purchase_times = []
    stock_read_times = []
    order_workers = Counter()

    print("Experiment 2: Purchase latency")

    for index in range(PURCHASE_COUNT):
        book_id = BOOK_IDS[index % len(BOOK_IDS)]

        # Prime the relevant book before each purchase
        before, _, _, _ = get_book(book_id)

        request_id = make_request_id(index)

        response, elapsed = timed_request(
            "POST",
            f"{FRONTEND_URL}/purchase",
            json={
                "request_id": request_id,
                "book_id": book_id,
                "quantity": 1
            }
        )

        result = response.json()

        assert result["message"] == "Order confirmed"
        assert result["order"]["status"] == "confirmed"
        assert result["order"]["book_id"] == book_id
        assert result["order"]["request_id"] == request_id

        worker = response.headers.get(
            "X-Order-Worker",
            "UNKNOWN"
        )

        expected_worker = (
            "primary" if index % 2 == 0 else "replica"
        )

        assert worker == expected_worker

        purchase_times.append(elapsed)
        order_workers[worker] += 1

        # Verify cache invalidation after a purchase
        after, read_time, status, _ = get_book(book_id)

        assert after["quantity"] == before["quantity"] - 1

        verify_cache_status(
            status,
            cache_enabled,
            "MISS"
        )

        stock_read_times.append(read_time)

        books[book_id]["quantity"] -= 1

        assert after == books[book_id]

    # Experiment 3: Catalog price updates
    update_times = []
    price_read_times = []

    print("Experiment 3: Price updates and consistency")

    for book_id in BOOK_IDS:
        before, _, _, _ = get_book(book_id)

        new_price = round(before["price"] + 1.0, 2)

        updated, elapsed = timed_request(
            "PATCH",
            f"{CATALOG_URL}/books/{book_id}",
            json={"price": new_price}
        )

        assert updated.json()["price"] == new_price

        update_times.append(elapsed)

        # The first lookup after updating must read fresh data
        after, read_time, status, _ = get_book(book_id)

        assert after["price"] == new_price

        verify_cache_status(
            status,
            cache_enabled,
            "MISS"
        )

        price_read_times.append(read_time)

        books[book_id]["price"] = new_price

        assert after == books[book_id]

        # A subsequent lookup should be a HIT when enabled
        again, _, status, _ = get_book(book_id)

        assert again == after

        verify_cache_status(
            status,
            cache_enabled,
            "HIT"
        )

    # Verify the complete Catalog state on both replicas
    primary_response, _ = timed_request(
        "GET",
        f"{CATALOG_URL}/books"
    )

    replica_response, _ = timed_request(
        "GET",
        f"{REPLICA_URL}/books"
    )

    primary_books = sorted(
        primary_response.json()["books"],
        key=lambda book: book["id"]
    )

    replica_books = sorted(
        replica_response.json()["books"],
        key=lambda book: book["id"]
    )

    assert primary_books == replica_books
    assert primary_books == [
        books[book_id]
        for book_id in BOOK_IDS
    ]

    assert sum(
        book["quantity"]
        for book in primary_books
    ) == 70 - PURCHASE_COUNT

    final_stats_response, _ = timed_request(
        "GET",
        f"{FRONTEND_URL}/api/cache/stats"
    )

    final_stats = final_stats_response.json()

    results = {
        "cache_mode": args.mode,
        "cold_lookup": summarize(cold_lookup_times),
        "book_lookup": summarize(query_times),
        "purchase": summarize(purchase_times),
        "lookup_after_purchase": summarize(stock_read_times),
        "price_update": summarize(update_times),
        "lookup_after_price_update": summarize(price_read_times),
        "query_cache_statuses": dict(query_cache_statuses),
        "catalog_workers": dict(catalog_workers),
        "order_workers": dict(order_workers),
        "initial_cache_stats": initial_stats,
        "final_cache_stats": final_stats,
        "initial_stock": 70,
        "final_stock": 70 - PURCHASE_COUNT,
        "catalog_consistency": "PASS",
        "cache_consistency": "PASS"
    }

    output_dir = (
        Path(__file__).resolve().parents[1] / "docs"
    )

    output_dir.mkdir(exist_ok=True)

    output_file = (
        output_dir / f"lab2-performance-{args.mode}.json"
    )

    output_file.write_text(
        json.dumps(results, indent=4),
        encoding="utf-8"
    )

    print("\n" + "=" * 65)
    print("PERFORMANCE RESULTS")
    print("=" * 65)

    metrics = [
        ("Cold lookup", "cold_lookup"),
        ("Book lookup", "book_lookup"),
        ("Purchase", "purchase"),
        ("Lookup after purchase", "lookup_after_purchase"),
        ("Price update", "price_update"),
        ("Lookup after price update", "lookup_after_price_update")
    ]

    for label, key in metrics:
        print(
            f"{label:<30}"
            f"{results[key]['average_ms']:>10.3f} ms"
        )

    print("\nCatalog workers:", dict(catalog_workers))
    print("Order workers:", dict(order_workers))
    print("Query cache statuses:", dict(query_cache_statuses))
    print("Final cache statistics:", final_stats)
    print("Initial total stock: 70")
    print("Final total stock:", 70 - PURCHASE_COUNT)
    print("Catalog consistency: PASS")
    print("Cache consistency: PASS")
    print(f"\nResults saved to: {output_file}")


if __name__ == "__main__":
    main()