import os
import sqlite3
import tempfile
import unittest
import importlib.util
import requests

from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
from concurrent.futures import ThreadPoolExecutor

from flask import Flask
from services.order import replication


DATABASE_FILE = (
    Path(__file__).resolve().parents[1]
    / "services"
    / "order"
    / "database.py"
)

TOKEN = "test-order-replication-token"


class OrderReplicationTests(unittest.TestCase):

    def load_database(self, name):
        db_path = Path(self.temp_dir.name) / f"{name}.db"

        spec = importlib.util.spec_from_file_location(
            name,
            DATABASE_FILE
        )

        database = importlib.util.module_from_spec(spec)

        with patch.dict(
            os.environ,
            {"ORDER_DB_PATH": str(db_path)}
        ):
            spec.loader.exec_module(database)

        database.init_db()

        return database

    def create_node(self, role, database):
        app = Flask(f"order-{role}")
        app.config["TESTING"] = True

        environment = {
            "ORDER_ROLE": role,
            "ORDER_PRIMARY_URL": (
                "http://primary" if role == "replica" else ""
            ),
            "ORDER_REPLICA_URL": (
                "http://replica" if role == "primary" else ""
            ),
            "ORDER_REPLICATION_TOKEN": TOKEN
        }

        with patch.dict(os.environ, environment):
            # Disable background synchronization in unit tests
            with patch.object(replication, "Thread"):
                node = replication.OrderReplication(
                    app,
                    database
                )

        return app, node

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

        self.primary_db = self.load_database("primary_db")
        self.replica_db = self.load_database("replica_db")

        self.primary_app, self.primary = self.create_node(
            "primary",
            self.primary_db
        )

        self.replica_app, self.replica = self.create_node(
            "replica",
            self.replica_db
        )

        self.fail_freeze = False
        self.fail_snapshot = False

        self.network_patch = patch.object(
            replication.requests,
            "post",
            side_effect=self.mock_post
        )

        self.network_patch.start()
        self.addCleanup(self.network_patch.stop)

    def mock_post(self, url, **kwargs):
        parsed = urlsplit(url)

        if parsed.netloc == "replica":
            if (
                self.fail_freeze
                and parsed.path == "/internal/replica/freeze"
            ):
                raise requests.ConnectionError(
                    "Replica unavailable"
                )

            if (
                self.fail_snapshot
                and parsed.path == "/internal/replica/snapshot"
            ):
                raise requests.ConnectionError(
                    "Snapshot delivery failed"
                )

            app = self.replica_app

        elif parsed.netloc == "primary":
            app = self.primary_app

        else:
            raise requests.ConnectionError(
                "Unknown service"
            )

        response = app.test_client().post(
            parsed.path,
            json=kwargs.get("json"),
            headers=kwargs.get("headers", {})
        )

        result = requests.Response()
        result.status_code = response.status_code
        result._content = response.get_data()
        result.headers.update(response.headers)
        result.url = url

        return result

    def synchronize(self):
        response = self.primary_app.test_client().post(
            "/internal/sync",
            headers={"X-Replication-Token": TOKEN}
        )

        self.assertEqual(response.status_code, 200)

    def assert_databases_match(self):
        self.assertEqual(
            self.primary_db.read_orders_snapshot(),
            self.replica_db.read_orders_snapshot()
        )

    def create_order(self, node, request_id):
        return node.create_order(
            request_id=request_id,
            book_id=5,
            quantity=1,
            total_price=45.0,
            status="pending"
        )

    def test_initial_synchronization(self):
        self.create_order(
            self.primary_db,
            "existing-order"
        )

        self.assertFalse(self.replica.replica_ready)

        self.synchronize()

        self.assertTrue(self.replica.replica_ready)
        self.assertFalse(self.primary.dirty)
        self.assert_databases_match()

    def test_primary_order_replication(self):
        self.synchronize()

        self.create_order(
            self.primary,
            "primary-order"
        )

        self.primary.update_order_status(
            "primary-order",
            "confirmed"
        )

        order = self.replica_db.get_order_by_request_id(
            "primary-order"
        )

        self.assertEqual(order["status"], "confirmed")
        self.assert_databases_match()

    def test_replica_order_replication(self):
        self.synchronize()

        self.create_order(
            self.replica,
            "replica-order"
        )

        self.replica.update_order_status(
            "replica-order",
            "confirmed"
        )

        order = self.primary_db.get_order_by_request_id(
            "replica-order"
        )

        self.assertEqual(order["status"], "confirmed")
        self.assert_databases_match()

    def test_stable_request_ownership(self):
        primary_count = 0
        replica_count = 0

        for index in range(100):
            request_id = f"request-{index}"

            primary_owns = self.primary.owns_request(
                request_id
            )

            replica_owns = self.replica.owns_request(
                request_id
            )

            self.assertNotEqual(
                primary_owns,
                replica_owns
            )

            if primary_owns:
                primary_count += 1
            else:
                replica_count += 1

        self.assertGreater(primary_count, 0)
        self.assertGreater(replica_count, 0)

    def test_concurrent_orders_from_both_nodes(self):
        self.synchronize()

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(
                self.create_order,
                self.primary,
                "concurrent-primary"
            )

            second = executor.submit(
                self.create_order,
                self.replica,
                "concurrent-replica"
            )

            first_id = first.result()
            second_id = second.result()

        self.assertNotEqual(first_id, second_id)

        snapshot = self.primary_db.read_orders_snapshot()

        self.assertEqual(len(snapshot["orders"]), 2)
        self.assert_databases_match()

    def test_replica_failure_prevents_write(self):
        self.synchronize()

        self.fail_freeze = True

        with self.assertRaises(sqlite3.DatabaseError):
            self.create_order(
                self.primary,
                "blocked-order"
            )

        order = self.primary_db.get_order_by_request_id(
            "blocked-order"
        )

        self.assertIsNone(order)
        self.assert_databases_match()

    def test_snapshot_failure_and_recovery(self):
        self.synchronize()

        self.fail_snapshot = True

        with self.assertRaises(sqlite3.DatabaseError):
            self.create_order(
                self.primary,
                "recovery-order"
            )

        self.assertTrue(self.primary.dirty)
        self.assertFalse(self.replica.replica_ready)

        # Restore communication and retry synchronization
        self.fail_snapshot = False

        order = self.replica.get_order_by_request_id(
            "recovery-order"
        )

        self.assertIsNotNone(order)
        self.assertEqual(order["status"], "pending")

        self.assertFalse(self.primary.dirty)
        self.assertTrue(self.replica.replica_ready)

        self.assert_databases_match()

    def test_unauthorized_synchronization(self):
        response = self.primary_app.test_client().post(
            "/internal/sync"
        )

        self.assertEqual(response.status_code, 403)

    def test_unauthorized_snapshot(self):
        response = self.replica_app.test_client().post(
            "/internal/replica/snapshot",
            json={}
        )

        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()