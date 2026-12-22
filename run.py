"""Windows launch helper. Reuse only a Twiggy Genie server at this address."""

import os
import sys
import threading
import time
import urllib.request
import webbrowser
from urllib.parse import urlsplit

from dotenv import load_dotenv

from local_db import ROOT, ensure_db

load_dotenv(ROOT / ".env")
url = os.environ.get("PUBLIC_URL", "http://127.0.0.1:8000").rstrip("/")


def running():
    try:
        with urllib.request.urlopen(url + "/", timeout=2) as r:
            return b"Twiggy Genie" in r.read(1024)
    except OSError:
        return False


def open_when_ready():
    for _ in range(80):
        if running():
            webbrowser.open(url)
            return
        time.sleep(0.5)


if __name__ == "__main__":
    if urlsplit(url).hostname not in ("localhost", "127.0.0.1"):
        raise SystemExit(
            "Use uvicorn backend.main:app behind HTTPS for remote deployments."
        )
    if running():
        print("Twiggy Genie is already running at", url)
        if "--open" in sys.argv:
            webbrowser.open(url)
    else:
        ensure_db()
        import uvicorn

        if "--open" in sys.argv:
            threading.Thread(target=open_when_ready, daemon=True).start()
        print("Open", url)
        if not os.getenv("SMTP_HOST"):
            print("Local verification inbox:", ROOT / ".local" / "mailbox.txt")
        uvicorn.run(
            "backend.main:app",
            host="127.0.0.1",
            port=urlsplit(url).port or 8000,
            access_log=False,
        )
