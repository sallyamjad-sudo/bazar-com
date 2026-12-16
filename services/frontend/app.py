import os
import hmac
import time
import requests

from threading import Thread
from flask import Flask, jsonify, request, render_template

try:
    from services.frontend.book_cache import BookCache
except ModuleNotFoundError:
    from book_cache import BookCache


app = Flask(__name__)


# Service configuration
CATALOG_URL = os.getenv(
    "CATALOG_URL",
    "http://localhost:5001"
)

ORDER_URL = os.getenv(
    "ORDER_URL",
    "http://localhost:5002"
)


# Cache configuration
CACHE_ENABLED = os.getenv(
    "CACHE_ENABLED", "false"
).lower() in ("true", "1", "yes")

CACHE_INVALIDATION_TOKEN = os.getenv(
    "CACHE_INVALIDATION_TOKEN", ""
)

book_cache = BookCache(enabled=CACHE_ENABLED)


# Bookstore Web Interface
@app.route("/", methods=["GET"])
def home():
    return render_template("index.html")


# System Monitoring Dashboard
@app.route("/dashboard", methods=["GET"])
def dashboard():
    return render_template("dashboard.html")


# Health Check
@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "service": "frontend",
        "status": "healthy"
    }), 200


# Live Health Monitoring API
@app.route("/api/system-health", methods=["GET"])
def system_health():
    services = {
        "frontend": "http://127.0.0.1:5000",
        "catalog": CATALOG_URL,
        "order": ORDER_URL
    }

    results = {}

    for name, base_url in services.items():
        start = time.perf_counter()

        try:
            response = requests.get(
                f"{base_url}/health",
                timeout=2
            )

            latency_ms = round(
                (time.perf_counter() - start) * 1000,
                2
            )

            data = response.json()

            healthy = (
                response.status_code == 200
                and data.get("status") == "healthy"
            )

            results[name] = {
                "status": "online" if healthy else "offline",
                "latency_ms": latency_ms if healthy else None
            }

        except (requests.exceptions.RequestException, ValueError):
            results[name] = {
                "status": "offline",
                "latency_ms": None
            }

    return jsonify({
        "services": results
    }), 200


# Cache Statistics API
@app.route("/api/cache/stats", methods=["GET"])
def cache_stats():
    return jsonify(book_cache.stats()), 200


# Authenticate internal cache invalidation requests
def cache_authorized():
    supplied_token = request.headers.get(
        "X-Cache-Token", ""
    )

    return bool(CACHE_INVALIDATION_TOKEN) and hmac.compare_digest(
        CACHE_INVALIDATION_TOKEN.encode("utf-8"),
        supplied_token.encode("utf-8")
    )


def valid_cache_operation(data):
    return (
        isinstance(data, dict)
        and type(data.get("book_id")) is int
        and data["book_id"] > 0
        and isinstance(data.get("operation_id"), str)
        and bool(data["operation_id"].strip())
    )


# Invalidate cached data before a Catalog write
@app.route("/internal/cache/begin", methods=["POST"])
def begin_cache_write():
    if not cache_authorized():
        return jsonify({
            "error": "Forbidden"
        }), 403

    data = request.get_json(silent=True)

    if not valid_cache_operation(data):
        return jsonify({
            "error": "Invalid cache operation"
        }), 400

    book_cache.begin_write(
        data["book_id"],
        data["operation_id"]
    )

    return jsonify({
        "status": "invalidated",
        "book_id": data["book_id"]
    }), 200


# Release cache invalidation after a Catalog write
@app.route("/internal/cache/end", methods=["POST"])
def end_cache_write():
    if not cache_authorized():
        return jsonify({
            "error": "Forbidden"
        }), 403

    data = request.get_json(silent=True)

    if not valid_cache_operation(data):
        return jsonify({
            "error": "Invalid cache operation"
        }), 400

    book_cache.end_write(
        data["book_id"],
        data["operation_id"]
    )

    return jsonify({
        "status": "released",
        "book_id": data["book_id"]
    }), 200


# Get All Books / Search by Topic
@app.route("/books", methods=["GET"])
@app.route("/search/<path:topic>", methods=["GET"])
def get_books(topic=None):
    try:
        params = {}

        if topic is None:
            topic = request.args.get("topic")

        if topic:
            params["topic"] = topic

        response = requests.get(
            f"{CATALOG_URL}/books",
            params=params,
            timeout=5
        )

        response.raise_for_status()

        return jsonify(response.json()), 200

    except requests.exceptions.RequestException:
        return jsonify({
            "error": "Catalog service unavailable"
        }), 503


# Get Book Information with In-memory Caching
@app.route("/books/<int:book_id>", methods=["GET"])
@app.route("/info/<int:book_id>", methods=["GET"])
def get_book(book_id):

    cached_book, generation, cache_status = (
        book_cache.lookup(book_id)
    )

    # Return cached data without contacting Catalog
    if cache_status == "HIT":
        result = jsonify(cached_book)
        result.headers["X-Cache"] = "HIT"

        return result, 200

    try:
        # Cache miss or bypass: query Catalog
        response = requests.get(
            f"{CATALOG_URL}/books/{book_id}",
            timeout=5
        )

        if response.status_code == 404:
            return jsonify({
                "error": "Book not found"
            }), 404

        response.raise_for_status()

        book = response.json()

        if not isinstance(book, dict):
            return jsonify({
                "error": "Invalid response from Catalog"
            }), 502

        # Store only valid cache-miss results
        if cache_status == "MISS":
            book_cache.store(
                book_id,
                book,
                generation
            )

        result = jsonify(book)
        result.headers["X-Cache"] = cache_status

        return result, 200

    except requests.exceptions.RequestException:
        return jsonify({
            "error": "Catalog service unavailable"
        }), 503


# Purchase a Book
@app.route("/purchase", methods=["POST"])
def purchase():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "error": "Invalid JSON body"
        }), 400

    try:
        response = requests.post(
            f"{ORDER_URL}/orders",
            json=data,
            timeout=10
        )

    except requests.exceptions.RequestException:
        return jsonify({
            "error": "Order service unavailable or result unknown"
        }), 503

    try:
        result = response.json()

    except ValueError:
        return jsonify({
            "error": "Invalid response from Order service"
        }), 502

    return jsonify(result), response.status_code


# Register the cache with the primary Catalog before enabling it
def bootstrap_cache():
    while True:
        try:
            response = requests.post(
                f"{CATALOG_URL}/internal/cache/register",
                headers={
                    "X-Cache-Token": CACHE_INVALIDATION_TOKEN
                },
                timeout=15
            )

            response.raise_for_status()

            book_cache.activate()

            print(
                "Frontend cache initialized successfully.",
                flush=True
            )

            return

        except requests.exceptions.RequestException:
            app.logger.warning(
                "Waiting for Catalog cache registration"
            )

            time.sleep(2)


if __name__ == "__main__":

    if CACHE_ENABLED and CACHE_INVALIDATION_TOKEN:
        Thread(
            target=bootstrap_cache,
            daemon=True,
            name="cache-bootstrap"
        ).start()

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False
    )