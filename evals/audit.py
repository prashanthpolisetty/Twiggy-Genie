"""Local regression runner. New PostgreSQL schema, local inbox and HTTP port on every run."""

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import uvicorn


@contextmanager
def isolated():
    schema = "twiggy_check_" + secrets.token_hex(12)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    os.environ.update(
        PGOPTIONS="-c search_path=" + schema,
        PUBLIC_URL=url,
        SMTP_HOST="",
        RESEND_API_KEY="",
        GEMINI_API_KEY="",
        TWIGGY_OFFLINE="1",
    )
    from backend.db import PRODUCTION, ROOT, engine, setup

    if PRODUCTION or engine.url.host not in {"localhost", "127.0.0.1"}:
        raise RuntimeError("Only local PostgreSQL is supported.")
    with engine.begin() as db:
        db.exec_driver_sql("create schema " + schema)
    try:
        with engine.connect() as db:
            assert db.exec_driver_sql("select current_schema()").scalar_one() == schema
        setup()
        with tempfile.TemporaryDirectory() as folder:
            from backend import auth, main

            auth.ROOT = Path(folder)
            server = uvicorn.Server(
                uvicorn.Config(
                    main.app,
                    host="127.0.0.1",
                    port=port,
                    access_log=False,
                    log_level="warning",
                )
            )
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            try:
                for _ in range(200):
                    if server.started:
                        break
                    time.sleep(0.05)
                if not server.started:
                    raise RuntimeError("Audit server did not start")
                yield url, auth.ROOT / ".local/mailbox.txt", ROOT
            finally:
                server.should_exit = True
                thread.join(timeout=15)
    finally:
        with engine.begin() as db:
            db.exec_driver_sql("drop schema " + schema + " cascade")
        engine.dispose()


def main():
    from .probe import probe

    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    with isolated() as (url, inbox, root):
        py = [sys.executable, "-B", "-m"]
        unit = subprocess.run(
            py + ["pytest", "tests", "-q", "--tb=short", "--disable-warnings"],
            check=False,
            cwd=root,
        )
        cases = subprocess.run(py + ["evals.run_evals"], check=False, cwd=root)
        report = probe(url, inbox)
        print("Checks", report["checks"], flush=True)
        browser = subprocess.run(
            ["node", "frontend/audit.cjs", url, str(inbox)],
            check=False,
            cwd=root,
            text=True,
            stdout=subprocess.PIPE,
        )
        report["browser"] = (
            json.loads(browser.stdout) if browser.returncode == 0 else {"failed": True}
        )
        report["pytest_exit"] = unit.returncode
        report["intents_exit"] = cases.returncode
        print("Browser", report["browser"])
        (root / "evals/audit-results.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf8"
        )
        if (
            unit.returncode
            or cases.returncode
            or browser.returncode
            or not all(report["checks"].values())
        ):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
