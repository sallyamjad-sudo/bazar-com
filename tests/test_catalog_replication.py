import os
import sys
import sqlite3
import requests
import tempfile
import unittest
import importlib.util

from pathlib import Path
from contextlib import closing
from urllib.parse import urlsplit
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from services.catalog import database
from services.catalog import replication


CATALOG_APP_PATH = (
    Path(__file__).resolve().parents[1]
    / "services"
    / "catalog"
    / "app.py"
)


class CatalogReplicationTests(unittest.TestCase):

    def setUp(self):
        # Independent temporary databases for both replicas
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

        self.primary_db = (
            Path(self.temp_dir.name) / "primary.db"
        )

        self.replica_db = (
            Path(self.temp_dir.name) / "replica.db"
        )

        self.headers = {
            "X-Replication-Token": "replication-test-token"
        }

        for db_path in (self.primary_db, self.replica_db):
            with patch.object(database, "DB_PATH", db_path):
                database.initialize_database()

        self.primary_app = self.create_catalog(
            "primary",
            self.primary_db
        )

        self.replica_app = self.create_catalog(
            "replica",
            self.replica_db
        )

        self.primary = self.primary_app.test_client()
        self.replica = self.replica_app.test_client()

        # Simulate REST communication between both services
        self.network_patch = patch.object(
            replication.requests,
            "post",
            side_effect=self.forward_request
        )

        self.mock_network = self.network_patch.start()
        self.addCleanup(self.network_patch.stop)

    def create_catalog(self, role, db_path):
        settings = {
            "CATALOG_ROLE": role,
            "CATALOG_REPLICATION_TOKEN": "replication-test-token",
            "CATALOG_PRIMARY_URL": "",
            "CATALOG_REPLICA_URL": (
                "http://catalog-replica:5001"
                if role == "primary"
                else ""
            )
        }

        module_name = f"catalog_test_{role}"

        spec = importlib.util.spec_from_file_location(
            module_name,
            CATALOG_APP_PATH
        )

        module = importlib.util.module_from_spec(spec)

        with patch.dict(os.environ, settings):
            with patch.dict(sys.modules, {
                "database": database,
                "replication": replication,
                module_name: module
            }):
                spec.loader.exec_module(module)

        module.DB_PATH = db_path
        module.app.config["TESTING"] = True

        return module.app

    def forward_request(
        self, url, json=None, headers=None, timeout=None
    ):
        path = urlsplit(url).path

        response = self.replica_app.test_client().post(
            path,
            json=json,
            headers=headers
        )

        result = requests.Response()
        result.status_code = response.status_code
        result.url = url
        result._content = response.get_data()

        return result

    def synchronize(self):
        response = self.primary.post(
            "/internal/sync",
            headers=self.headers
        )

        self.assertEqual(response.status_code, 200)

    def test_replica_rejects_reads_before_sync(self):
        response = self.replica.get("/books")

        self.assertEqual(response.status_code, 503)

    def test_initial_synchronization(self):
        self.synchronize()

        primary = self.primary.get("/books")
        replica = self.replica.get("/books")

        self.assertEqual(primary.status_code, 200)
        self.assertEqual(replica.status_code, 200)
        self.assertEqual(primary.json, replica.json)
        self.assertEqual(len(replica.json["books"]), 7)

    def test_automatic_price_synchronization(self):
        self.synchronize()

        response = self.primary.patch(
            "/books/5",
            json={"price": 50.0}
        )

        self.assertEqual(response.status_code, 200)

        primary = self.primary.get("/books/5")
        replica = self.replica.get("/books/5")

        self.assertEqual(primary.json["price"], 50.0)
        self.assertEqual(replica.json["price"], 50.0)

    def test_reservation_synchronization(self):
        self.synchronize()

        data = {
            "request_id": "replication-reservation-001",
            "quantity": 2
        }

        first = self.primary.post(
            "/books/5/reserve",
            json=data
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json["status"], "reserved")

        second = self.primary.post(
            "/books/5/reserve",
            json=data
        )

        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            second.json["status"],
            "already_reserved"
        )

        for client in (self.primary, self.replica):
            response = client.get("/books/5")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json["quantity"], 8)

        # Verify reservation information in both databases
        for db_path in (self.primary_db, self.replica_db):
            with closing(sqlite3.connect(db_path)) as connection:
                count = connection.execute(
                    """
                    SELECT COUNT(*)
                    FROM reservations
                    WHERE request_id = ?
                    """,
                    ("replication-reservation-001",)
                ).fetchone()[0]

            self.assertEqual(count, 1)

    def test_replica_rejects_direct_writes(self):
        self.synchronize()

        response = self.replica.patch(
            "/books/5",
            json={"price": 99.0}
        )

        self.assertEqual(response.status_code, 403)

        response = self.replica.post(
            "/books/5/reserve",
            json={
                "request_id": "invalid-replica-write",
                "quantity": 1
            }
        )

        self.assertEqual(response.status_code, 403)

    def test_replica_failure_prevents_write(self):
        self.synchronize()

        original = self.primary.get("/books/5").json

        self.mock_network.side_effect = (
            requests.exceptions.ConnectionError(
                "Replica unavailable"
            )
        )

        response = self.primary.patch(
            "/books/5",
            json={"price": 99.0}
        )

        self.assertEqual(response.status_code, 503)

        current = self.primary.get("/books/5").json

        self.assertEqual(current, original)

    def test_failed_snapshot_blocks_replica_reads(self):
        self.synchronize()

        def fail_snapshot(
            url, json=None, headers=None, timeout=None
        ):
            if url.endswith("/internal/replica/snapshot"):
                raise requests.exceptions.ConnectionError(
                    "Snapshot delivery failed"
                )

            return self.forward_request(
                url,
                json=json,
                headers=headers,
                timeout=timeout
            )

        self.mock_network.side_effect = fail_snapshot

        response = self.primary.patch(
            "/books/5",
            json={"price": 50.0}
        )

        self.assertEqual(response.status_code, 503)

        response = self.replica.get("/books/5")

        self.assertEqual(response.status_code, 503)

        # Recover by synchronizing the current primary data
        self.mock_network.side_effect = self.forward_request

        self.synchronize()

        response = self.replica.get("/books/5")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["price"], 50.0)

    def test_unauthorized_synchronization(self):
        response = self.primary.post("/internal/sync")

        self.assertEqual(response.status_code, 403)

    def test_concurrent_duplicate_reservations(self):
        self.synchronize()

        def reserve():
            with self.primary_app.test_client() as client:
                response = client.post(
                    "/books/5/reserve",
                    json={
                        "request_id": "replication-concurrent-001",
                        "quantity": 2
                    }
                )

                return response.status_code, response.json

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(reserve)
                for _ in range(2)
            ]

            results = [
                future.result()
                for future in futures
            ]

        self.assertEqual(
            [result[0] for result in results],
            [200, 200]
        )

        statuses = sorted(
            result[1]["status"]
            for result in results
        )

        self.assertEqual(
            statuses,
            ["already_reserved", "reserved"]
        )

        for client in (self.primary, self.replica):
            response = client.get("/books/5")

            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json["quantity"], 8)


if __name__ == "__main__":
    unittest.main()