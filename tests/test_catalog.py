
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# Allow importing the Catalog Service
CATALOG_DIR = Path(__file__).resolve().parents[1] / "services" / "catalog"
sys.path.insert(0, str(CATALOG_DIR))

import app as catalog_app
import database


class CatalogTests(unittest.TestCase):

    def setUp(self):
        # Create a separate temporary database for each test
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_catalog.db"

        self.db_patch = patch.object(database, "DB_PATH", self.db_path)
        self.app_db_patch = patch.object(catalog_app, "DB_PATH", self.db_path)

        self.db_patch.start()
        self.app_db_patch.start()

        database.initialize_database()

        catalog_app.app.config["TESTING"] = True
        self.client = catalog_app.app.test_client()

    def tearDown(self):
        self.app_db_patch.stop()
        self.db_patch.stop()
        self.temp_dir.cleanup()

    def test_health(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["status"], "healthy")

    def test_search_books(self):
        response = self.client.get("/books?topic=distributed")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json["books"]), 2)

    def test_get_existing_book(self):
        response = self.client.get("/books/2")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["title"], "RPCs for Noobs")

    def test_get_missing_book(self):
        response = self.client.get("/books/99")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json["error"], "Book not found")

    def test_update_price(self):
        response = self.client.patch(
            "/books/2",
            json={"price": 35.0}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["price"], 35.0)
        self.assertEqual(response.json["quantity"], 10)

    def test_reject_negative_price(self):
        response = self.client.patch(
            "/books/2",
            json={"price": -10}
        )

        self.assertEqual(response.status_code, 400)

    def test_reserve_book(self):
        response = self.client.post("/books/2/reserve")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["remaining_quantity"], 9)

    def test_out_of_stock(self):
        self.client.patch("/books/4", json={"quantity": 0})

        response = self.client.post("/books/4/reserve")

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json["error"], "Book out of stock")


if __name__ == "__main__":
    unittest.main()
