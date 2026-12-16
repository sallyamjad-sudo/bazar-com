from threading import Lock


class BookCache:
    """Thread-safe in-memory cache for book lookup requests."""

    def __init__(self, enabled=False):
        self.enabled = enabled
        self.ready = False

        self.entries = {}
        self.pending_writes = {}

        self.generation = 0
        self.lock = Lock()

        self.hits = 0
        self.misses = 0
        self.bypasses = 0
        self.invalidations = 0

    def activate(self):
        # Enable cache reads after synchronization with Catalog
        with self.lock:
            self.entries.clear()
            self.generation += 1
            self.ready = True

    def lookup(self, book_id):
        with self.lock:

            # Bypass cache when disabled or not ready
            if not self.enabled or not self.ready:
                self.bypasses += 1
                return None, None, "BYPASS"

            # Do not use cached data during an active write
            if self.pending_writes.get(book_id):
                self.bypasses += 1
                return None, None, "BYPASS"

            if book_id in self.entries:
                self.hits += 1

                return (
                    self.entries[book_id].copy(),
                    self.generation,
                    "HIT"
                )

            self.misses += 1

            return None, self.generation, "MISS"

    def store(self, book_id, book, generation):
        with self.lock:

            if not self.enabled or not self.ready:
                return False

            # Do not cache data during an active write
            if self.pending_writes.get(book_id):
                return False

            # Reject results fetched before an invalidation
            if generation != self.generation:
                return False

            self.entries[book_id] = book.copy()

            return True

    def begin_write(self, book_id, operation_id):
        # Invalidate cached data before database updates
        with self.lock:

            self.entries.pop(book_id, None)
            self.generation += 1

            operations = self.pending_writes.setdefault(
                book_id, set()
            )

            if operation_id not in operations:
                operations.add(operation_id)
                self.invalidations += 1

    def end_write(self, book_id, operation_id):
        # Allow fresh caching after the write finishes
        with self.lock:

            self.entries.pop(book_id, None)
            self.generation += 1

            operations = self.pending_writes.get(book_id)

            if operations is not None:
                operations.discard(operation_id)

                if not operations:
                    self.pending_writes.pop(book_id, None)

    def clear(self):
        with self.lock:
            self.entries.clear()
            self.generation += 1

    def stats(self):
        with self.lock:

            total = self.hits + self.misses

            hit_rate = (
                round(self.hits / total * 100, 2)
                if total > 0
                else 0.0
            )

            return {
                "enabled": self.enabled,
                "ready": self.ready,
                "entries": len(self.entries),
                "hits": self.hits,
                "misses": self.misses,
                "bypasses": self.bypasses,
                "invalidations": self.invalidations,
                "hit_rate": hit_rate,
                "blocked_books": len(self.pending_writes)
            }