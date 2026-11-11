
import os
import time
import requests

from flask import Flask, jsonify, request, render_template

app = Flask(__name__)


# Bookstore Web Interface
@app.route("/", methods=["GET"])
def home():
    return render_template("index.html")


# System Monitoring Dashboard
@app.route("/dashboard", methods=["GET"])
def dashboard():
    return render_template("dashboard.html")


CATALOG_URL = os.getenv(
    "CATALOG_URL",
    "http://localhost:5001"
)

ORDER_URL = os.getenv(
    "ORDER_URL",
    "http://localhost:5002"
)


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


# Get Book Information by ID
@app.route("/books/<int:book_id>", methods=["GET"])
@app.route("/info/<int:book_id>", methods=["GET"])
def get_book(book_id):
    try:
        response = requests.get(
            f"{CATALOG_URL}/books/{book_id}",
            timeout=5
        )

        if response.status_code == 404:
            return jsonify({
                "error": "Book not found"
            }), 404

        response.raise_for_status()

        return jsonify(response.json()), 200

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


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False
    )
