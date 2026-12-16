import os
import sqlite3
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).parent / "catalog.db"
DB_PATH = Path(os.getenv("CATALOG_DB_PATH", str(DEFAULT_DB_PATH)))


def initialize_database():
    connection = sqlite3.connect(DB_PATH)

    try:
        # Create books table
        connection.execute("""
            CREATE TABLE IF NOT EXISTS books (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                topic TEXT NOT NULL,
                price REAL NOT NULL CHECK (price >= 0),
                quantity INTEGER NOT NULL CHECK (quantity >= 0)
            )
        """)

        # Create reservations table
        connection.execute("""
            CREATE TABLE IF NOT EXISTS reservations (
                request_id TEXT PRIMARY KEY,
                book_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                status TEXT NOT NULL DEFAULT 'reserved',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (book_id) REFERENCES books(id)
            )
        """)

        # Initial catalog data - Lab 1 and Lab 2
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
                "undergraduate school",
                25.0,
                10
            ),

            # New books - Lab 2
            (
                5,
                "How to finish Project 3 on time",
                "distributed systems",
                45.0,
                10
            ),
            (
                6,
                "Why theory classes are so hard.",
                "undergraduate school",
                35.0,
                10
            ),
            (
                7,
                "Spring in the Pioneer Valley",
                "undergraduate school",
                25.0,
                10
            )
        ]

        # Insert missing books without overwriting existing data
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