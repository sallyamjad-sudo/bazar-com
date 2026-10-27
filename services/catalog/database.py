
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "catalog.db"


def initialize_database():
    connection = sqlite3.connect(DB_PATH)

    try:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS books (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                topic TEXT NOT NULL,
                price REAL NOT NULL CHECK (price >= 0),
                quantity INTEGER NOT NULL CHECK (quantity >= 0)
            )
        """)

        books = [
            (
                1,
                "How to get a good grade in DOS in 40 minutes a day",
                "distributed systems",
                40.0,
                10
            ),
            (
                2,
                "RPCs for Noobs",
                "distributed systems",
                30.0,
                10
            ),
            (
                3,
                "Xen and the Art of Surviving Undergraduate School",
                "undergraduate school",
                35.0,
                10
            ),
            (
                4,
                "Cooking for the Impatient Undergrad",
                "cooking",
                25.0,
                10
            )
        ]

        connection.executemany("""
            INSERT OR IGNORE INTO books
            (id, title, topic, price, quantity)
            VALUES (?, ?, ?, ?, ?)
        """, books)

        connection.commit()

    finally:
        connection.close()


if __name__ == "__main__":
    initialize_database()
    print("Catalog database initialized successfully.")
