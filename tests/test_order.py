
import importlib
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch, call

# Import Order Service
order_app = importlib.import_module("services.order.app")
order_db = importlib.import_module("services.order.database")


class OrderTests(unittest.TestCase):

    def setUp(self):
        # Use a separate temporary database
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_orders.db"

        self.db_patch = patch.object(
            order_db,
            "DB_PATH",
            str(self.db_path)
        )
        self.db_patch.start()

        order_db.init_db()

        order_app.app.config["TESTING"] = True
        self.client = order_app.app.test_client()

    def tearDown(self):
        self.db_patch.stop()
        self.temp_dir.cleanup()

    def test_health(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["status"], "healthy")

    @patch.object(order_app, "reserve_book")
    @patch.object(order_app, "fetch_book")
    def test_create_order(self, mock_fetch, mock_reserve):
        mock_fetch.return_value = {
            "id": 2,
            "price": 35.0,
            "quantity": 10
        }

        mock_reserve.return_value = Mock(status_code=200)

        response = self.client.post(
            "/orders",
            json={
                "request_id": "test-order-001",
                "book_id": 2,
                "quantity": 2
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["order"]["status"], "confirmed")
        self.assertEqual(response.json["order"]["total_price"], 70.0)

        mock_reserve.assert_called_once_with(
            2, 2, "test-order-001"
        )

    @patch.object(order_app, "reserve_book")
    @patch.object(order_app, "fetch_book")
    def test_duplicate_order(self, mock_fetch, mock_reserve):
        mock_fetch.return_value = {
            "id": 2,
            "price": 35.0,
            "quantity": 10
        }

        mock_reserve.return_value = Mock(status_code=200)

        data = {
            "request_id": "test-duplicate-001",
            "book_id": 2,
            "quantity": 1
        }

        first = self.client.post("/orders", json=data)
        second = self.client.post("/orders", json=data)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)

        self.assertEqual(
            first.json["order"]["id"],
            second.json["order"]["id"]
        )

        # Reservation must happen only once
        mock_reserve.assert_called_once()

    @patch.object(order_app, "reserve_book")
    @patch.object(order_app, "fetch_book")
    def test_insufficient_stock(self, mock_fetch, mock_reserve):
        mock_fetch.return_value = {
            "id": 2,
            "price": 35.0,
            "quantity": 3
        }

        mock_reserve.return_value = Mock(
            status_code=409,
            json=lambda: {"error": "Book out of stock"}
        )

        response = self.client.post(
            "/orders",
            json={
                "request_id": "test-stock-001",
                "book_id": 2,
                "quantity": 100
            }
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json["status"], "rejected")

        saved_order = order_db.get_order_by_request_id(
            "test-stock-001"
        )

        self.assertEqual(saved_order["status"], "rejected")

    def test_invalid_quantity(self):
        response = self.client.post(
            "/orders",
            json={
                "request_id": "test-invalid-001",
                "book_id": 2,
                "quantity": -1
            }
        )

        self.assertEqual(response.status_code, 400)

    @patch.object(order_app, "reserve_book")
    @patch.object(order_app, "fetch_book")
    def test_recovery_after_catalog_failure(
        self, mock_fetch, mock_reserve
    ):
        mock_fetch.return_value = {
            "id": 2,
            "price": 35.0,
            "quantity": 10
        }

        # First attempt: Catalog connection fails
        # Second attempt: Reservation succeeds
        mock_reserve.side_effect = [
            order_app.requests.exceptions.ConnectionError(),
            Mock(status_code=200)
        ]

        data = {
            "request_id": "test-recovery-001",
            "book_id": 2,
            "quantity": 1
        }

        first = self.client.post("/orders", json=data)

        self.assertEqual(first.status_code, 503)
        self.assertEqual(first.json["status"], "pending")

        pending_order = order_db.get_order_by_request_id(
            "test-recovery-001"
        )

        self.assertIsNotNone(pending_order)
        self.assertEqual(pending_order["status"], "pending")

        # Retry using the same request ID
        second = self.client.post("/orders", json=data)

        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            second.json["order"]["status"],
            "confirmed"
        )

        # Verify the same order was recovered
        self.assertEqual(
            second.json["order"]["id"],
            pending_order["id"]
        )

        mock_reserve.assert_has_calls([
            call(2, 1, "test-recovery-001"),
            call(2, 1, "test-recovery-001")
        ])

        self.assertEqual(mock_reserve.call_count, 2)

        confirmed_order = order_db.get_order_by_request_id(
            "test-recovery-001"
        )

        self.assertEqual(
            confirmed_order["status"],
            "confirmed"
        )

    @patch.object(order_app, "reserve_book")
    @patch.object(order_app, "fetch_book")
    def test_concurrent_orders_same_request_id(
        self, mock_fetch, mock_reserve
    ):
        mock_fetch.return_value = {
            "id": 2,
            "price": 35.0,
            "quantity": 10
        }

        mock_reserve.return_value = Mock(status_code=200)

        data = {
            "request_id": "concurrent-order-001",
            "book_id": 2,
            "quantity": 1
        }

        def place_purchase():
            # Each thread uses its own Flask test client
            with order_app.app.test_client() as client:
                response = client.post(
                    "/orders",
                    json=data
                )

                return {
                    "status_code": response.status_code,
                    "data": response.get_json()
                }

        # Send two requests concurrently
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(place_purchase)
                for _ in range(2)
            ]

            results = [
                future.result()
                for future in futures
            ]

        # Both requests should succeed
        self.assertEqual(
            [result["status_code"] for result in results],
            [200, 200]
        )

        # Both responses should reference the same order
        order_ids = [
            result["data"]["order"]["id"]
            for result in results
        ]

        self.assertEqual(order_ids[0], order_ids[1])

        # Only one order should exist in SQLite
        with order_db.get_connection() as connection:
            count = connection.execute(
                """
                SELECT COUNT(*)
                FROM orders
                WHERE request_id = ?
                """,
                ("concurrent-order-001",)
            ).fetchone()[0]

        self.assertEqual(count, 1)

        # Catalog may receive multiple attempts.
        # Its idempotency prevents duplicate stock deduction.
        self.assertGreaterEqual(
            mock_reserve.call_count,
            1
        )

    @patch.object(order_app, "reserve_book")
    @patch.object(order_app, "update_order_status")
    def test_order_already_confirmed_by_another_request(
        self, mock_update, mock_reserve
    ):
        request_id = "race-confirmed-001"

        order_db.create_order(
            request_id=request_id,
            book_id=2,
            quantity=1,
            total_price=35.0,
            status="pending"
        )

        pending_order = order_db.get_order_by_request_id(
            request_id
        )

        mock_reserve.return_value = Mock(status_code=200)

        def another_request_confirms(req_id, status):
            order_db.update_order_status(req_id, status)
            return False

        mock_update.side_effect = another_request_confirms

        with order_app.app.app_context():
            response, status_code = order_app.complete_order(
                pending_order
            )

        self.assertEqual(status_code, 200)
        self.assertEqual(
            response.get_json()["order"]["status"],
            "confirmed"
        )

        saved_order = order_db.get_order_by_request_id(
            request_id
        )

        self.assertEqual(saved_order["status"], "confirmed")

        mock_reserve.assert_called_once_with(
            2, 1, request_id
        )


if __name__ == "__main__":
    unittest.main()
