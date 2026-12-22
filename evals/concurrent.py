"""Small, bounded local concurrency check with a separate authenticated cart per client."""

import json
import math
import re
import secrets
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Barrier

import httpx

from .audit import isolated


def main():
    workers = 6
    barrier = Barrier(workers)
    with isolated() as (url, inbox, root), ExitStack() as stack:
        clients = []
        for index in range(workers):
            client = stack.enter_context(
                httpx.Client(
                    base_url=url + "/api/v1/", headers={"X-Twiggy": "web"}, timeout=12
                )
            )
            form = {
                "email": secrets.token_hex(10) + "@example.test",
                "name": "QA",
                "password": secrets.token_urlsafe(24),
            }
            client.post("auth/account/register", json=form).raise_for_status()
            code = re.search(r"Use (\w+)", inbox.read_text(encoding="utf8"))[1]
            client.post(
                "auth/account/verify", json={**form, "code": code}
            ).raise_for_status()
            client.put(
                "profile",
                json={
                    "city": "Bengaluru",
                    "lat": 12.972,
                    "lng": 77.595,
                    "address": f"QA {index}",
                },
            ).raise_for_status()
            clients.append(client)

        def scenario(index):
            samples = []
            client = clients[index]
            barrier.wait(timeout=10)
            for _ in range(5):

                def timed(label, method, path, **kw):
                    start = time.perf_counter()
                    result = client.request(method, path, **kw)
                    result.raise_for_status()
                    samples.append((label, (time.perf_counter() - start) * 1000))
                    return result.json()

                n = index + 1
                assert (
                    timed("search", "GET", "dishes/search?query=D0001")[0]["price"]
                    == 343
                )
                assert timed(
                    "add",
                    "POST",
                    "cart/items",
                    json={"dish_id": "D0001", "quantity": n},
                )["cart"] == {"D0001": n}
                cart = timed("quote", "GET", "cart")
                assert cart["total"] == n * 343 and cart["address"] == f"QA {index}"
                assert timed("clear", "DELETE", "cart")["cart"] == {}
            return samples

        with ThreadPoolExecutor(workers) as pool:
            start = time.perf_counter()
            replies = [r for batch in pool.map(scenario, range(workers)) for r in batch]
            elapsed = time.perf_counter() - start
        results = {
            "users": workers,
            "requests": len(replies),
            "elapsed_s": round(elapsed, 3),
            "requests_per_s": round(len(replies) / elapsed, 1),
            "latency": {},
        }
        for name in ("search", "add", "quote", "clear"):
            values = sorted(v for key, v in replies if key == name)
            results["latency"][name] = {
                "n": len(values),
                "median_ms": round(statistics.median(values), 1),
                "p95_ms": round(values[math.ceil(len(values) * 0.95) - 1], 1),
            }
        print(results)
        (root / "evals/concurrent-results.json").write_text(
            json.dumps(results, indent=2) + "\n", encoding="utf8"
        )


if __name__ == "__main__":
    main()
