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

from services.frontend.book_cache import BookCache
from services.catalog import database
from services.catalog import replication


ROOT = Path(__file__).resolve().parents[1]


class BookCacheTests(unittest.TestCase):

    def setUp(self):
        self.cache = BookCache(enabled=True)
        self.cache.activate()

        self.book = {
            "id": 5,
            "price": 45.0,
            "quantity": 10
        }

    def test_disabled_cache_bypasses(self):
        cache = BookCache(enabled=False)
        cache.activate()

        data, generation, status = cache.lookup(5)

        self.assertIsNone(data)
        self.assertEqual(status, "BYPASS")

    def test_old_result_cannot_repopulate_cache(self):
        _, generation, status = self.cache.lookup(5)

        self.assertEqual(status, "MISS")

        # Invalidation occurs while a query is in progress
        self.cache.begin_write(5, "operation-001")
        self.cache.end_write(5, "operation-001")

        stored = self.cache.store(
            5,
            self.book,
            generation
        )

        self.assertFalse(stored)
        self.assertEqual(self.cache.stats()["entries"], 0)

    def test_cache_bypasses_during_pending_write(self):
        _, generation, _ = self.cache.lookup(5)

        self.cache.store(
            5,
            self.book,
            generation
        )

        self.cache.begin_write(5, "operation-002")

        data, generation, status = self.cache.lookup(5)

        self.assertIsNone(data)
        self.assertEqual(status, "BYPASS")

        self.assertEqual(
            self.cache.stats()["blocked_books"],
            1
        )

        self.cache.end_write(5, "operation-002")

        _, _, status = self.cache.lookup(5)

        self.assertEqual(status, "MISS")


class CacheIntegrationTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

        self.db_path = (
            Path(self.temp_dir.name) / "catalog.db"
        )

        self.token = "cache-test-token"

        self.settings = {
            "CATALOG_ROLE": "primary",
            "CATALOG_REPLICA_URL": "",
            "CATALOG_PRIMARY_URL": "",
            "CATALOG_CACHE_URL": "http://frontend:5000",
            "CATALOG_URL": "http://catalog:5001",
            "CACHE_ENABLED": "true",
            "CACHE_INVALIDATION_TOKEN": self.token
        }

        with patch.object(database, "DB_PATH", self.db_path):
            database.initialize_database()

        with patch.dict(os.environ, self.settings):
            self.catalog_module = self.load_module(
                "cache_test_catalog",
                ROOT / "services/catalog/app.py",
                {
                    "database": database,
                    "replication": replication
                }
            )

            self.frontend_module = self.load_module(
                "cache_test_frontend",
                ROOT / "services/frontend/app.py"
            )

        self.catalog_module.DB_PATH = self.db_path

        self.catalog_module.app.config["TESTING"] = True
        self.frontend_module.app.config["TESTING"] = True

        self.catalog = (
            self.catalog_module.app.test_client()
        )

        self.frontend = (
            self.frontend_module.app.test_client()
        )

        self.cache_events = []

        # Simulate HTTP communication between services
        self.get_patch = patch.object(
            requests,
            "get",
            side_effect=self.forward_get
        )

        self.post_patch = patch.object(
            requests,
            "post",
            side_effect=self.forward_post
        )

        self.mock_get = self.get_patch.start()
        self.mock_post = self.post_patch.start()

        self.addCleanup(self.get_patch.stop)
        self.addCleanup(self.post_patch.stop)

        response = self.catalog.post(
            "/internal/cache/register",
            headers={
                "X-Cache-Token": self.token
            }
        )

        self.assertEqual(response.status_code, 200)

        self.frontend_module.book_cache.activate()

    def load_module(self, name, path, imports=None):
        spec = importlib.util.spec_from_file_location(
            name,
            path
        )

        module = importlib.util.module_from_spec(spec)

        replacements = dict(imports or {})
        replacements[name] = module

        with patch.dict(sys.modules, replacements):
            spec.loader.exec_module(module)

        return module

    def convert_response(self, response, url):
        result = requests.Response()

        result.status_code = response.status_code
        result.url = url
        result._content = response.get_data()
        result.encoding = "utf-8"

        return result

    def forward_get(self, url, params=None, timeout=None):
        path = urlsplit(url).path

        response = (
            self.catalog_module.app.test_client().get(
                path,
                query_string=params
            )
        )

        return self.convert_response(response, url)

    def forward_post(
        self, url, json=None, headers=None, timeout=None
    ):
        path = urlsplit(url).path

        # Record database values when invalidation is sent
        if path in (
            "/internal/cache/begin",
            "/internal/cache/end"
        ):
            with closing(
                sqlite3.connect(self.db_path)
            ) as connection:

                row = connection.execute(
                    """
                    SELECT price, quantity
                    FROM books
                    WHERE id = ?
                    """,
                    (json["book_id"],)
                ).fetchone()

            self.cache_events.append(
                (path, row)
            )

        response = (
            self.frontend_module.app.test_client().post(
                path,
                json=json,
                headers=headers
            )
        )

        return self.convert_response(response, url)

    def test_cache_hit_and_miss(self):
        first = self.frontend.get("/info/5")
        second = self.frontend.get("/info/5")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)

        self.assertEqual(first.headers["X-Cache"], "MISS")
        self.assertEqual(second.headers["X-Cache"], "HIT")

        self.assertEqual(first.json, second.json)

        # Only one request should reach Catalog
        self.assertEqual(self.mock_get.call_count, 1)

    def test_price_update_invalidates_before_write(self):
        self.frontend.get("/info/5")

        response = self.catalog.patch(
            "/books/5",
            json={"price": 55.0}
        )

        self.assertEqual(response.status_code, 200)

        # Verify invalidation happened before database write
        self.assertEqual(
            self.cache_events,
            [
                ("/internal/cache/begin", (45.0, 10)),
                ("/internal/cache/end", (55.0, 10))
            ]
        )

        response = self.frontend.get("/info/5")

        self.assertEqual(response.headers["X-Cache"], "MISS")
        self.assertEqual(response.json["price"], 55.0)

        response = self.frontend.get("/info/5")

        self.assertEqual(response.headers["X-Cache"], "HIT")
        self.assertEqual(response.json["price"], 55.0)

    def test_reservation_invalidates_cached_stock(self):
        self.frontend.get("/info/5")

        response = self.catalog.post(
            "/books/5/reserve",
            json={
                "request_id": "cache-test-reservation",
                "quantity": 2
            }
        )

        self.assertEqual(response.status_code, 200)

        response = self.frontend.get("/info/5")

        self.assertEqual(response.headers["X-Cache"], "MISS")
        self.assertEqual(response.json["quantity"], 8)

        response = self.frontend.get("/info/5")

        self.assertEqual(response.headers["X-Cache"], "HIT")
        self.assertEqual(response.json["quantity"], 8)

    def test_invalidation_failure_prevents_write(self):
        self.frontend.get("/info/5")

        def fail_invalidation(
            url, json=None, headers=None, timeout=None
        ):
            if url.endswith("/internal/cache/begin"):
                raise requests.exceptions.ConnectionError(
                    "Cache unavailable"
                )

            return self.forward_post(
                url,
                json=json,
                headers=headers,
                timeout=timeout
            )

        self.mock_post.side_effect = fail_invalidation

        with self.assertLogs(
            self.catalog_module.app.logger,
            level="ERROR"
        ):
            response = self.catalog.patch(
                "/books/5",
                json={"price": 99.0}
            )

        self.assertEqual(response.status_code, 503)

        response = self.catalog.get("/books/5")

        self.assertEqual(response.json["price"], 45.0)

    def test_release_failure_keeps_cache_blocked(self):
        self.frontend.get("/info/5")

        def fail_release(
            url, json=None, headers=None, timeout=None
        ):
            if url.endswith("/internal/cache/end"):
                raise requests.exceptions.ConnectionError(
                    "Cache release failed"
                )

            return self.forward_post(
                url,
                json=json,
                headers=headers,
                timeout=timeout
            )

        self.mock_post.side_effect = fail_release

        with self.assertLogs(
            self.catalog_module.app.logger,
            level="ERROR"
        ):
            response = self.catalog.patch(
                "/books/5",
                json={"price": 55.0}
            )

        self.assertEqual(response.status_code, 503)

        response = self.frontend.get("/info/5")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Cache"], "BYPASS")
        self.assertEqual(response.json["price"], 55.0)


if __name__ == "__main__":
    unittest.main()