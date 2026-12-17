import json
import hashlib
import unittest
import requests

from unittest.mock import patch

from services.frontend import app as frontend_app
from services.frontend.book_cache import BookCache


class LoadBalancingTests(unittest.TestCase):

    def setUp(self):
        configurations = {
            "CATALOG_URL": "http://catalog-primary",
            "CATALOG_REPLICA_URL": "http://catalog-replica",
            "ORDER_URL": "http://order-primary",
            "ORDER_REPLICA_URL": "http://order-replica",
            "catalog_index": 0,
            "book_cache": BookCache(enabled=False)
        }

        for name, value in configurations.items():
            patcher = patch.object(
                frontend_app,
                name,
                value
            )

            patcher.start()
            self.addCleanup(patcher.stop)

        self.client = frontend_app.app.test_client()

    def make_response(self, status, data, worker=None):
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(data).encode("utf-8")

        response.headers["Content-Type"] = "application/json"

        if worker is not None:
            response.headers["X-Order-Worker"] = worker

        return response

    def find_request_id(self, role):
        expected = 0 if role == "primary" else 1

        for index in range(1000):
            request_id = f"load-test-{index}"

            digest = hashlib.sha256(
                request_id.encode("utf-8")
            ).digest()

            if digest[0] % 2 == expected:
                return request_id

        self.fail("Could not generate request ID")

    @patch.object(frontend_app.requests, "get")
    def test_catalog_round_robin(self, mock_get):
        mock_get.return_value = self.make_response(
            200,
            {"books": []}
        )

        workers = []

        for _ in range(6):
            response = self.client.get("/books")

            self.assertEqual(response.status_code, 200)

            workers.append(
                response.headers["X-Catalog-Worker"]
            )

        self.assertEqual(
            workers,
            ["primary", "replica"] * 3
        )

        self.assertEqual(mock_get.call_count, 6)

    @patch.object(frontend_app.requests, "get")
    def test_catalog_fallback_on_connection_error(self, mock_get):
        mock_get.side_effect = [
            requests.ConnectionError("Primary unavailable"),
            self.make_response(200, {"books": []})
        ]

        response = self.client.get("/books")

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.headers["X-Catalog-Worker"],
            "replica"
        )

        self.assertEqual(mock_get.call_count, 2)

    @patch.object(frontend_app.requests, "get")
    def test_catalog_fallback_when_replica_not_ready(self, mock_get):
        frontend_app.catalog_index = 1

        mock_get.side_effect = [
            self.make_response(
                503,
                {"error": "Replica is not synchronized"}
            ),
            self.make_response(200, {"books": []})
        ]

        response = self.client.get("/books")

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.headers["X-Catalog-Worker"],
            "primary"
        )

    @patch.object(frontend_app.requests, "get")
    def test_both_catalog_servers_unavailable(self, mock_get):
        mock_get.side_effect = requests.ConnectionError(
            "Catalog unavailable"
        )

        response = self.client.get("/books")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(mock_get.call_count, 2)

    @patch.object(frontend_app.requests, "get")
    def test_missing_book_does_not_retry(self, mock_get):
        mock_get.return_value = self.make_response(
            404,
            {"error": "Book not found"}
        )

        response = self.client.get("/info/999")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(mock_get.call_count, 1)

    @patch.object(frontend_app.requests, "post")
    def test_order_requests_distributed_to_both_workers(
        self, mock_post
    ):
        for role in ("primary", "replica"):
            mock_post.return_value = self.make_response(
                200,
                {"message": "Order confirmed"},
                worker=role
            )

            request_id = self.find_request_id(role)

            data = {
                "request_id": request_id,
                "book_id": 5,
                "quantity": 1
            }

            response = self.client.post(
                "/purchase",
                json=data
            )

            self.assertEqual(response.status_code, 200)

            self.assertEqual(
                response.headers["X-Order-Worker"],
                role
            )

            mock_post.assert_called_with(
                f"http://order-{role}/orders",
                json=data,
                timeout=45
            )

    @patch.object(frontend_app.requests, "post")
    def test_repeated_purchase_uses_same_worker(self, mock_post):
        mock_post.return_value = self.make_response(
            200,
            {"message": "Order confirmed"},
            worker="replica"
        )

        data = {
            "request_id": self.find_request_id("replica"),
            "book_id": 5,
            "quantity": 1
        }

        for _ in range(3):
            response = self.client.post(
                "/purchase",
                json=data
            )

            self.assertEqual(response.status_code, 200)

        urls = [
            call.args[0]
            for call in mock_post.call_args_list
        ]

        self.assertEqual(
            urls,
            ["http://order-replica/orders"] * 3
        )

    @patch.object(frontend_app.requests, "post")
    def test_purchase_does_not_blindly_retry(self, mock_post):
        mock_post.side_effect = requests.Timeout(
            "Order result unknown"
        )

        response = self.client.post(
            "/purchase",
            json={
                "request_id": self.find_request_id("primary"),
                "book_id": 5,
                "quantity": 1
            }
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(mock_post.call_count, 1)


if __name__ == "__main__":
    unittest.main()