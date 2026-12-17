import os
import hmac
import sqlite3
import hashlib
import requests

from uuid import uuid4
from time import sleep
from threading import Lock, Thread
from flask import jsonify, request


class OrderReplication:

    def __init__(self, app, database):
        self.app = app
        self.database = database

        self.role = os.getenv(
            "ORDER_ROLE", "primary"
        )

        self.primary_url = os.getenv(
            "ORDER_PRIMARY_URL", ""
        ).rstrip("/")

        self.replica_url = os.getenv(
            "ORDER_REPLICA_URL", ""
        ).rstrip("/")

        self.token = os.getenv(
            "ORDER_REPLICATION_TOKEN", ""
        )

        self.write_lock = Lock()
        self.state_lock = Lock()
        self.workflow_lock = Lock()

        self.replica_ready = False
        self.active_operation = None

        # Track whether the primary requires synchronization
        self.dirty = bool(self.replica_url)

        self.register_routes()

        if (
            self.role == "replica"
            and self.primary_url
            and self.token
        ):
            Thread(
                target=self.bootstrap_replica,
                daemon=True,
                name="order-bootstrap"
            ).start()

    @property
    def enabled(self):
        return bool(
            self.primary_url or self.replica_url
        )

    def authorized(self):
        supplied_token = request.headers.get(
            "X-Replication-Token", ""
        )

        return bool(self.token) and hmac.compare_digest(
            self.token.encode("utf-8"),
            supplied_token.encode("utf-8")
        )

    # Assign each request ID to a stable order worker
    def owns_request(self, request_id):
        if not self.enabled:
            return True

        digest = hashlib.sha256(
            request_id.encode("utf-8")
        ).digest()

        owner = (
            "primary" if digest[0] % 2 == 0
            else "replica"
        )

        return owner == self.role

    def forward_purchase(self, data):
        peer_url = (
            self.replica_url
            if self.role == "primary"
            else self.primary_url
        )

        return requests.post(
            f"{peer_url}/orders",
            json=data,
            timeout=30
        )

    def send_to_replica(self, path, data):
        response = requests.post(
            f"{self.replica_url}{path}",
            json=data,
            headers={
                "X-Replication-Token": self.token
            },
            timeout=5
        )

        response.raise_for_status()

    def freeze_replica(self, operation_id):
        self.send_to_replica(
            "/internal/replica/freeze",
            {
                "operation_id": operation_id
            }
        )

    def push_snapshot(self, operation_id):
        snapshot = self.database.read_orders_snapshot()

        self.send_to_replica(
            "/internal/replica/snapshot",
            {
                "operation_id": operation_id,
                "snapshot": snapshot
            }
        )

        self.dirty = False

    def synchronize_locked(self):
        if not self.replica_url:
            return

        self.dirty = True

        operation_id = str(uuid4())

        self.freeze_replica(operation_id)
        self.push_snapshot(operation_id)

    def local_write(self, operation, **kwargs):
        # All database writes are coordinated by the primary
        with self.write_lock:

            if not self.replica_url:
                return operation(**kwargs)

            operation_id = str(uuid4())
            self.dirty = True

            try:
                self.freeze_replica(operation_id)

            except requests.RequestException as error:
                raise sqlite3.DatabaseError(
                    "Order replica unavailable; write not performed"
                ) from error

            try:
                return operation(**kwargs)

            finally:
                # Synchronize even after a failed or duplicate write
                try:
                    self.push_snapshot(operation_id)

                except (requests.RequestException, sqlite3.Error) as error:
                    raise sqlite3.DatabaseError(
                        "Order synchronization failed; result may be unknown"
                    ) from error

    def local_read(self, request_id):
        with self.write_lock:

            # Recover pending synchronization before using order state
            if self.dirty:
                try:
                    self.synchronize_locked()

                except (requests.RequestException, sqlite3.Error) as error:
                    raise sqlite3.DatabaseError(
                        "Order synchronization unavailable"
                    ) from error

            return self.database.get_order_by_request_id(
                request_id
            )

    def primary_call(self, path, data):
        try:
            response = requests.post(
                f"{self.primary_url}{path}",
                json=data,
                headers={
                    "X-Replication-Token": self.token
                },
                timeout=15
            )

            if response.status_code == 409:
                raise sqlite3.IntegrityError(
                    "Duplicate order request"
                )

            response.raise_for_status()

            result = response.json()

            if not isinstance(result, dict):
                raise ValueError(
                    "Invalid primary response"
                )

            return result

        except (requests.RequestException, ValueError) as error:
            raise sqlite3.DatabaseError(
                "Primary order service unavailable"
            ) from error

    def create_order(
        self,
        request_id,
        book_id,
        quantity,
        total_price,
        status="pending"
    ):
        data = {
            "request_id": request_id,
            "book_id": book_id,
            "quantity": quantity,
            "total_price": total_price,
            "status": status
        }

        if self.role == "replica":
            result = self.primary_call(
                "/internal/orders/create",
                data
            )

            return result["order_id"]

        return self.local_write(
            self.database.create_order,
            **data
        )

    def get_order_by_request_id(self, request_id):
        if self.role == "replica":
            result = self.primary_call(
                "/internal/orders/read",
                {
                    "request_id": request_id
                }
            )

            return result["order"]

        return self.local_read(request_id)

    def update_order_status(self, request_id, status):
        data = {
            "request_id": request_id,
            "status": status
        }

        if self.role == "replica":
            result = self.primary_call(
                "/internal/orders/status",
                data
            )

            return result["updated"]

        return self.local_write(
            self.database.update_order_status,
            **data
        )

    def register_routes(self):
        app = self.app

        @app.route(
            "/internal/replica/freeze",
            methods=["POST"]
        )
        def freeze():
            if (
                self.role != "replica"
                or not self.authorized()
            ):
                return jsonify({
                    "error": "Forbidden"
                }), 403

            data = request.get_json(silent=True)

            if (
                not isinstance(data, dict)
                or not isinstance(
                    data.get("operation_id"), str
                )
                or not data["operation_id"]
            ):
                return jsonify({
                    "error": "Invalid operation ID"
                }), 400

            with self.state_lock:
                self.replica_ready = False

                self.active_operation = (
                    data["operation_id"]
                )

            return jsonify({
                "status": "frozen"
            }), 200

        @app.route(
            "/internal/replica/snapshot",
            methods=["POST"]
        )
        def receive_snapshot():
            if (
                self.role != "replica"
                or not self.authorized()
            ):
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

            with self.state_lock:
                if (
                    self.active_operation is None
                    or data.get("operation_id")
                    != self.active_operation
                ):
                    return jsonify({
                        "error": "Invalid synchronization operation"
                    }), 409

                try:
                    self.database.apply_orders_snapshot(
                        data["snapshot"]
                    )

                except (sqlite3.Error, KeyError, TypeError):
                    self.replica_ready = False

                    app.logger.exception(
                        "Order snapshot application failed"
                    )

                    return jsonify({
                        "error": "Snapshot could not be applied"
                    }), 500

                self.replica_ready = True
                self.active_operation = None

            return jsonify({
                "status": "synchronized"
            }), 200

        @app.route(
            "/internal/replica/status",
            methods=["GET"]
        )
        def replication_status():
            if self.role == "replica":
                with self.state_lock:
                    ready = self.replica_ready
            else:
                with self.write_lock:
                    ready = not self.dirty

            return jsonify({
                "role": self.role,
                "ready": ready
            }), 200

        @app.route(
            "/internal/sync",
            methods=["POST"]
        )
        def manual_sync():
            if (
                self.role != "primary"
                or not self.replica_url
                or not self.authorized()
            ):
                return jsonify({
                    "error": "Forbidden"
                }), 403

            try:
                with self.write_lock:
                    self.synchronize_locked()

            except (requests.RequestException, sqlite3.Error):
                app.logger.exception(
                    "Order replica synchronization failed"
                )

                return jsonify({
                    "error": "Synchronization failed"
                }), 503

            return jsonify({
                "status": "synchronized"
            }), 200

        @app.route(
            "/internal/orders/create",
            methods=["POST"]
        )
        def internal_create():
            if (
                self.role != "primary"
                or not self.authorized()
            ):
                return jsonify({
                    "error": "Forbidden"
                }), 403

            data = request.get_json(silent=True)

            if not isinstance(data, dict):
                return jsonify({
                    "error": "Invalid order data"
                }), 400

            try:
                order_id = self.create_order(
                    request_id=data["request_id"],
                    book_id=data["book_id"],
                    quantity=data["quantity"],
                    total_price=data["total_price"],
                    status="pending"
                )

            except (KeyError, TypeError):
                return jsonify({
                    "error": "Invalid order data"
                }), 400

            except sqlite3.IntegrityError:
                return jsonify({
                    "error": "Duplicate order request"
                }), 409

            except sqlite3.Error:
                return jsonify({
                    "error": "Order database unavailable"
                }), 503

            return jsonify({
                "order_id": order_id
            }), 200

        @app.route(
            "/internal/orders/read",
            methods=["POST"]
        )
        def internal_read():
            if (
                self.role != "primary"
                or not self.authorized()
            ):
                return jsonify({
                    "error": "Forbidden"
                }), 403

            data = request.get_json(silent=True)

            if (
                not isinstance(data, dict)
                or not isinstance(data.get("request_id"), str)
            ):
                return jsonify({
                    "error": "Invalid request ID"
                }), 400

            try:
                order = self.get_order_by_request_id(
                    data["request_id"]
                )

            except sqlite3.Error:
                return jsonify({
                    "error": "Order database unavailable"
                }), 503

            return jsonify({
                "order": order
            }), 200

        @app.route(
            "/internal/orders/status",
            methods=["POST"]
        )
        def internal_update_status():
            if (
                self.role != "primary"
                or not self.authorized()
            ):
                return jsonify({
                    "error": "Forbidden"
                }), 403

            data = request.get_json(silent=True)

            if (
                not isinstance(data, dict)
                or not isinstance(data.get("request_id"), str)
                or data.get("status") not in (
                    "confirmed", "rejected"
                )
            ):
                return jsonify({
                    "error": "Invalid status update"
                }), 400

            try:
                updated = self.update_order_status(
                    data["request_id"],
                    data["status"]
                )

            except sqlite3.Error:
                return jsonify({
                    "error": "Order database unavailable"
                }), 503

            return jsonify({
                "updated": updated
            }), 200

    def bootstrap_replica(self):
        while True:
            with self.state_lock:
                if self.replica_ready:
                    return

            try:
                response = requests.post(
                    f"{self.primary_url}/internal/sync",
                    headers={
                        "X-Replication-Token": self.token
                    },
                    timeout=15
                )

                response.raise_for_status()

                with self.state_lock:
                    if self.replica_ready:
                        self.app.logger.info(
                            "Order replica synchronized successfully"
                        )

                        return

            except requests.RequestException:
                self.app.logger.warning(
                    "Waiting for Order replica synchronization"
                )

            sleep(2)