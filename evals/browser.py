"""Run only the isolated Chromium journey while iterating on the UI."""

import os
import subprocess
import sys

from .audit import isolated


def browser_run(url, inbox, root):
    from unittest.mock import patch

    import httpx

    from backend import agent

    # Fault injection lives only inside the disposable browser test server.
    with (
        patch.object(agent, "KEY", "test"),
        patch.object(
            httpx.AsyncClient, "post", side_effect=httpx.ReadTimeout("test outage")
        ),
    ):
        browser = subprocess.run(
            ["node", "frontend/audit.cjs", url, str(inbox)],
            check=False,
            cwd=root,
            text=True,
            stdout=subprocess.PIPE,
            env={**os.environ, "TWIGGY_BROWSER_FAILURE": "1"},
        )
    return browser


if __name__ == "__main__":
    with isolated() as args:
        result = browser_run(*args)
        print(result.stdout)
        sys.exit(result.returncode)
