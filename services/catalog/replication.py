import os
import hmac
import sqlite3
import requests

from uuid import uuid4
from threading import Lock, Thread
from time import sleep
from contextlib import closing
from flask import jsonify, request, g, make_response


def register_replication(app, role, get_db_path):
    replica_url = os.getenv(
        "CATALOG_REPLICA_URL", ""
    ).rstrip("/")

    primary_url = os.getenv(
        "CATALOG_PRIMARY_URL", ""
    ).rstrip("/")

    token = os.getenv("CATALOG_REPLICATION_TOKEN", "")

    # Cache invalidation configuration
    cache_url = os.getenv(
        "CATALOG_CACHE_URL", ""
    ).rstrip("/")

    cache_token = os.getenv(
        "CACHE_INVALIDATION_TOKEN", ""
    )

    # Serialize primary writes
    write_lock = Lock()

    # Protect replica synchronization state
    state_lock = Lock()

    replica_ready = False
    active_operation = None

    write_endpoints = {
        "update_book",
        "reserve_book"
    }

    read_endpoints = {
        "search_books",
        "get_book_info"
    }

    def authorized():
        supplied_token = request.headers.get(
            "X-Replication-Token", ""
        )

        return bool(token) and hmac.compare_digest(
            token.encode("utf-8"),
            supplied_token.encode("utf-8")
        )

    def cache_authorized():
        supplied_token = request.headers.get(
            "X-Cache-Token", ""
        )

        return bool(cache_token) and hmac.compare_digest(
            cache_token.encode("utf-8"),
            supplied_token.encode("utf-8")
        )

    def read_snapshot():
        # Read books and reservations in one transaction
        with closing(
            sqlite3.connect(get_db_path(), timeout=10)
        ) as connection:

            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN")

            books = connection.execute(
                "SELECT * FROM books"
            ).fetchall()

            reservations = connection.execute(
                "SELECT * FROM reservations"
            ).fetchall()

            connection.commit()

            return {
                "books": [dict(row) for row in books],
                "reservations": [
                    dict(row) for row in reservations
                ]
            }

    def apply_snapshot(snapshot):
        # Apply the complete snapshot atomically
        with closing(
            sqlite3.connect(get_db_path(), timeout=10)
        ) as connection:

            with connection:
                connection.execute("BEGIN IMMEDIATE")

                connection.execute(
                    "DELETE FROM reservations"
                )

                connection.execute(
                    "DELETE FROM books"
                )

                connection.executemany(
                    """
                    INSERT INTO books
                    (id, title, topic, price, quantity)
                    VALUES
                    (:id, :title, :topic, :price, :quantity)
                    """,
                    snapshot["books"]
                )

                connection.executemany(
                    """
                    INSERT INTO reservations
                    (
                        request_id,
                        book_id,
                        quantity,
                        status,
                        created_at
                    )
                    VALUES
                    (
                        :request_id,
                        :book_id,
                        :quantity,
                        :status,
                        :created_at
                    )
                    """,
                    snapshot["reservations"]
                )

    def send_to_replica(path, data):
        response = requests.post(
            f"{replica_url}{path}",
            json=data,
            headers={
                "X-Replication-Token": token
            },
            timeout=5
        )

        response.raise_for_status()

    def freeze_replica(operation_id):
        # Prevent stale reads before changing primary data
        send_to_replica(
            "/internal/replica/freeze",
            {"operation_id": operation_id}
        )

    def synchronize_replica(operation_id):
        snapshot = read_snapshot()

        send_to_replica(
            "/internal/replica/snapshot",
            {
                "operation_id": operation_id,
                "snapshot": snapshot
            }
        )

    def send_cache_event(path, book_id, operation_id):
        response = requests.post(
            f"{cache_url}{path}",
            json={
                "book_id": book_id,
                "operation_id": operation_id
            },
            headers={
                "X-Cache-Token": cache_token
            },
            timeout=3
        )

        response.raise_for_status()

    def invalidate_cache(book_id, operation_id):
        # Server-push invalidation before database writes
        send_cache_event(
            "/internal/cache/begin",
            book_id,
            operation_id
        )

    def release_cache(book_id, operation_id):
        # Allow fresh caching after the write completes
        send_cache_event(
            "/internal/cache/end",
            book_id,
            operation_id
        )

    # Frontend cache registration
    @app.route(
        "/internal/cache/register",
        methods=["POST"]
    )
    def register_cache():

        if (
            role != "primary"
            or not cache_url
            or not cache_authorized()
        ):
            return jsonify({
                "error": "Forbidden"
            }), 403

        # Wait until any existing write has completed
        with write_lock:
            return jsonify({
                "status": "registered"
            }), 200

    @app.route(
        "/internal/replica/freeze",
        methods=["POST"]
    )
    def freeze():
        nonlocal replica_ready, active_operation

        if role != "replica" or not authorized():
            return jsonify({
                "error": "Forbidden"
            }), 403

        data = request.get_json(silent=True)

        if (
            not isinstance(data, dict)
            or not isinstance(data.get("operation_id"), str)
            or not data["operation_id"]
        ):
            return jsonify({
                "error": "Invalid operation ID"
            }), 400

        with state_lock:
            replica_ready = False
            active_operation = data["operation_id"]

        return jsonify({
            "status": "frozen"
        }), 200

    @app.route(
        "/internal/replica/snapshot",
        methods=["POST"]
    )
    def receive_snapshot():
        nonlocal replica_ready, active_operation

        if role != "replica" or not authorized():
            return jsonify({
                "error": "Forbidden"
            }), 403

        data = request.get_json(silent=True)

        if (
            not isinstance(data, dict)
            or not isinstance(data.get("snapshot"), dict)
        ):
            return jsonify({
                "error": "Invalid snapshot"
            }), 400

        with state_lock:
            if (
                active_operation is None
                or data.get("operation_id") != active_operation
            ):
                return jsonify({
                    "error": "Invalid synchronization operation"
                }), 409

            try:
                apply_snapshot(data["snapshot"])

            except (sqlite3.Error, KeyError, TypeError):
                replica_ready = False

                app.logger.exception(
                    "Replica synchronization failed"
                )

                return jsonify({
                    "error": "Snapshot could not be applied"
                }), 500

            replica_ready = True
            active_operation = None

        return jsonify({
            "status": "synchronized"
        }), 200

    @app.route(
        "/internal/replica/status",
        methods=["GET"]
    )
    def replication_status():
        with state_lock:
            ready = (
                replica_ready if role == "replica" else True
            )

        return jsonify({
            "role": role,
            "ready": ready
        }), 200

    @app.route(
        "/internal/sync",
        methods=["POST"]
    )
    def manual_sync():

        # Used for initial synchronization and recovery
        if (
            role != "primary"
            or not replica_url
            or not authorized()
        ):
            return jsonify({
                "error": "Forbidden"
            }), 403

        with write_lock:
            operation_id = str(uuid4())

            try:
                freeze_replica(operation_id)
                synchronize_replica(operation_id)

            except (requests.RequestException, sqlite3.Error):
                app.logger.exception(
                    "Synchronization failed"
                )

                return jsonify({
                    "error": "Replica synchronization failed"
                }), 503

        return jsonify({
            "status": "synchronized"
        }), 200

    @app.before_request
    def before_replication():

        # Do not serve reads from an unsynchronized replica
        if (
            role == "replica"
            and request.endpoint in read_endpoints
        ):
            with state_lock:
                if not replica_ready:
                    return jsonify({
                        "error": "Replica is not synchronized"
                    }), 503

        # Standalone mode remains supported for Lab 1 tests
        if (
            role != "primary"
            or request.endpoint not in write_endpoints
            or not (replica_url or cache_url)
        ):
            return None

        book_id = (request.view_args or {}).get("book_id")

        if cache_url and (
            type(book_id) is not int or book_id <= 0
        ):
            return jsonify({
                "error": "Invalid book ID"
            }), 400

        write_lock.acquire()
        g.replication_locked = True

        operation_id = str(uuid4())

        # Step 1: Freeze replica before writing
        if replica_url:
            try:
                freeze_replica(operation_id)

            except requests.RequestException:
                return jsonify({
                    "error": "Replica unavailable; write not performed"
                }), 503

            g.replication_operation = operation_id

        # Step 2: Invalidate cache before writing
        if cache_url:
            g.cache_operation = operation_id
            g.cache_book_id = book_id

            try:
                invalidate_cache(
                    book_id,
                    operation_id
                )

            except requests.RequestException:
                app.logger.exception(
                    "Cache invalidation failed before write"
                )

                return jsonify({
                    "error": (
                        "Cache invalidation failed; "
                        "write not performed"
                    )
                }), 503

        # Step 3: Allow the application to perform the write

    @app.after_request
    def after_replication(response):

        operation_id = getattr(
            g, "replication_operation", None
        )

        cache_operation = getattr(
            g, "cache_operation", None
        )

        cache_book_id = getattr(
            g, "cache_book_id", None
        )

        synchronization_error = None

        # Step 4: Synchronize replica after database operation
        if operation_id is not None:
            try:
                synchronize_replica(operation_id)

            except (requests.RequestException, sqlite3.Error):
                app.logger.exception(
                    "Replica synchronization failed after write"
                )

                synchronization_error = (
                    "Synchronization failed; "
                    "write result may be unknown"
                )

        # Step 5: Release cache after database operation
        if cache_operation is not None:
            try:
                release_cache(
                    cache_book_id,
                    cache_operation
                )

            except requests.RequestException:
                app.logger.exception(
                    "Cache release failed after write"
                )

                if synchronization_error is None:
                    synchronization_error = (
                        "Cache release failed; "
                        "write result may be unknown"
                    )

        if synchronization_error is not None:
            return make_response(jsonify({
                "error": synchronization_error
            }), 503)

        return response

    @app.teardown_request
    def release_replication_lock(error=None):
        if getattr(g, "replication_locked", False):
            g.replication_locked = False
            write_lock.release()

    # Automatically synchronize the replica on startup
    def bootstrap_replica():
        while True:
            with state_lock:
                if replica_ready:
                    return

            try:
                response = requests.post(
                    f"{primary_url}/internal/sync",
                    headers={
                        "X-Replication-Token": token
                    },
                    timeout=15
                )

                response.raise_for_status()

                with state_lock:
                    if replica_ready:
                        app.logger.info(
                            "Initial replica synchronization completed"
                        )
                        return

            except requests.RequestException:
                app.logger.warning(
                    "Waiting for initial replica synchronization"
                )

            sleep(2)

    # Start background synchronization only on the replica
    if role == "replica" and primary_url and token:
        Thread(
            target=bootstrap_replica,
            daemon=True,
            name="catalog-bootstrap"
        ).start()