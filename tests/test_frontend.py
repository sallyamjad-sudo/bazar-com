
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import importlib.util

FRONTEND_DIR = Path(__file__).resolve().parents[1] / "services" / "frontend"
FRONTEND_APP_PATH = FRONTEND_DIR / "app.py"

spec = importlib.util.spec_from_file_location(
    "frontend_app",
    FRONTEND_APP_PATH
)
frontend_app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(frontend_app)


class FrontendTests(unittest.TestCase):

    def setUp(self):
        frontend_app.app.config["TESTING"] = True
        self.client = frontend_app.app.test_client()

    def test_health(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["service"], "frontend")
        self.assertEqual(response.json["status"], "healthy")

    @patch.object(frontend_app.requests, "get")
    def test_get_all_books(self, mock_get):
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "books": [{"id": 1, "title": "Book 1"}]
        }
        mock_get.return_value = mock_response

        response = self.client.get("/books")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json["books"]), 1)

        mock_get.assert_called_once_with(
            f"{frontend_app.CATALOG_URL}/books",
            params={},
            timeout=5
        )

    @patch.object(frontend_app.requests, "get")
    def test_search_by_topic(self, mock_get):
        mock_get.return_value.json.return_value = {
            "books": []
        }

        response = self.client.get("/books?topic=cooking")

        self.assertEqual(response.status_code, 200)

        mock_get.assert_called_once_with(
            f"{frontend_app.CATALOG_URL}/books",
            params={"topic": "cooking"},
            timeout=5
        )

    @patch.object(frontend_app.requests, "get")
    def test_get_existing_book(self, mock_get):
        mock_get.return_value.status_code = 200
        mock_get.return_value.json.return_value = {
            "id": 2,
            "title": "RPCs for Noobs"
        }

        response = self.client.get("/books/2")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["id"], 2)

    @patch.object(frontend_app.requests, "get")
    def test_get_missing_book(self, mock_get):
        mock_get.return_value.status_code = 404

        response = self.client.get("/books/999")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.json["error"],
            "Book not found"
        )

    @patch.object(frontend_app.requests, "get")
    def test_catalog_unavailable(self, mock_get):
        mock_get.side_effect = (
            frontend_app.requests.exceptions.ConnectionError()
        )

        response = self.client.get("/books")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json["error"],
            "Catalog service unavailable"
        )

    # ----------------------------------
    # Purchase Endpoint Tests
    # ----------------------------------

    @patch.object(frontend_app.requests, "post")
    def test_purchase_success(self, mock_post):
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {
            "message": "Order confirmed",
            "order": {
                "id": 1,
                "request_id": "purchase-test-001",
                "book_id": 2,
                "quantity": 1,
                "status": "confirmed",
                "total_price": 35.0
            }
        }

        purchase_data = {
            "request_id": "purchase-test-001",
            "book_id": 2,
            "quantity": 1
        }

        response = self.client.post(
            "/purchase",
            json=purchase_data
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json["order"]["status"],
            "confirmed"
        )

        mock_post.assert_called_once_with(
            f"{frontend_app.ORDER_URL}/orders",
            json=purchase_data,
            timeout=10
        )

    @patch.object(frontend_app.requests, "post")
    def test_purchase_out_of_stock(self, mock_post):
        mock_post.return_value.status_code = 409
        mock_post.return_value.json.return_value = {
            "error": "Reservation rejected",
            "details": {
                "error": "Book out of stock"
            },
            "status": "rejected"
        }

        response = self.client.post(
            "/purchase",
            json={
                "request_id": "purchase-stock-001",
                "book_id": 2,
                "quantity": 100
            }
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json["status"],
            "rejected"
        )
        self.assertEqual(
            response.json["details"]["error"],
            "Book out of stock"
        )

    @patch.object(frontend_app.requests, "post")
    def test_order_service_unavailable(self, mock_post):
        mock_post.side_effect = (
            frontend_app.requests.exceptions.ConnectionError()
        )

        response = self.client.post(
            "/purchase",
            json={
                "request_id": "purchase-error-001",
                "book_id": 2,
                "quantity": 1
            }
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json["error"],
            "Order service unavailable or result unknown"
        )

    @patch.object(frontend_app.requests, "post")
    def test_purchase_preserves_request_id(self, mock_post):
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {
            "message": "Order already confirmed",
            "order": {
                "id": 1,
                "request_id": "purchase-repeat-001",
                "status": "confirmed"
            }
        }

        purchase_data = {
            "request_id": "purchase-repeat-001",
            "book_id": 2,
            "quantity": 1
        }

        first = self.client.post(
            "/purchase",
            json=purchase_data
        )

        second = self.client.post(
            "/purchase",
            json=purchase_data
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)

        self.assertEqual(mock_post.call_count, 2)

        # Both attempts must use the same request ID.
        for call in mock_post.call_args_list:
            self.assertEqual(
                call.kwargs["json"]["request_id"],
                "purchase-repeat-001"
            )


if __name__ == "__main__":
    unittest.main()
