
import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE_URL = "http://localhost:5100"
BOOK_ID = 1
TOTAL_REQUESTS = 50
EXPECTED_STOCK = 10


def request_json(path, method="GET", payload=None):
    data = None
    headers = {}

    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = Request(
        BASE_URL + path,
        data=data,
        headers=headers,
        method=method
    )

    try:
        with urlopen(request, timeout=30) as response:
            return response.status, json.load(response)

    except HTTPError as error:
        try:
            body = json.load(error)
        except (ValueError, OSError):
            body = {}
        return error.code, body


def purchase_book(index):
    payload = {
        "request_id": f"demo-{uuid.uuid4()}-{index}",
        "book_id": BOOK_ID,
        "quantity": 1
    }

    try:
        status_code, response = request_json(
            "/purchase", "POST", payload
        )

        order = response.get("order") or {}
        order_status = order.get("status")

        if order_status == "confirmed":
            return "confirmed"

        if order_status == "rejected" or status_code == 409:
            return "rejected"

        return f"unexpected HTTP {status_code}"

    except (URLError, TimeoutError, OSError, ValueError) as error:
        return f"error: {error}"


def main():
    print("=" * 55)
    print("BAZAR.COM - CONCURRENCY STRESS TEST")
    print("=" * 55)

    try:
        _, book = request_json(f"/info/{BOOK_ID}")
        initial_stock = book["quantity"]
    except (URLError, TimeoutError, OSError, ValueError, KeyError):
        print("ERROR: Demo server is not available.")
        return

    print(f"Book ID: {BOOK_ID}")
    print(f"Initial stock: {initial_stock}")
    print(f"Concurrent requests: {TOTAL_REQUESTS}")

    if initial_stock != EXPECTED_STOCK:
        print("STOPPED: Expected a fresh demo database with 10 books.")
        return

    print("\nSending concurrent purchase requests...\n")

    start = time.perf_counter()

    with ThreadPoolExecutor(max_workers=TOTAL_REQUESTS) as executor:
        futures = [
            executor.submit(purchase_book, i)
            for i in range(TOTAL_REQUESTS)
        ]
        results = [future.result() for future in as_completed(futures)]

    duration = time.perf_counter() - start

    _, final_book = request_json(f"/info/{BOOK_ID}")
    final_stock = final_book["quantity"]

    successful = results.count("confirmed")
    rejected = results.count("rejected")
    errors = TOTAL_REQUESTS - successful - rejected

    print("=" * 55)
    print("RESULTS")
    print("=" * 55)
    print(f"Total requests:       {TOTAL_REQUESTS}")
    print(f"Successful purchases: {successful}")
    print(f"Rejected purchases:   {rejected}")
    print(f"Other errors:         {errors}")
    print(f"Initial stock:        {initial_stock}")
    print(f"Final stock:          {final_stock}")
    print(f"Execution time:       {duration:.2f} seconds")

    if (
        successful == EXPECTED_STOCK
        and rejected == TOTAL_REQUESTS - EXPECTED_STOCK
        and errors == 0
        and final_stock == 0
    ):
        print("\nPASS - NO OVERSELLING!")
    else:
        print("\nCHECK - Results require investigation.")
        for result in results:
            if result not in ("confirmed", "rejected"):
                print(result)


if __name__ == "__main__":
    main()
