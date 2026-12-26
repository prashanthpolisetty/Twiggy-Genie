"""Run evaluation in a new local database, never the developer's working database."""

import os
import secrets
import subprocess
import sys


def main():
    from backend.db import PRODUCTION, engine

    if PRODUCTION or engine.url.host not in {"localhost", "127.0.0.1"}:
        raise RuntimeError("Use a local PostgreSQL role with CREATEDB.")
    name = "twiggy_eval_" + secrets.token_hex(10)
    env = {
        **os.environ,
        "DATABASE_URL": engine.url.set(database=name).render_as_string(
            hide_password=False
        ),
        "SMTP_HOST": "",
        "RESEND_API_KEY": "",
        "TWIGGY_OFFLINE": "1",
        "GEMINI_API_KEY": "",
        "PYTHONIOENCODING": "utf-8",
    }
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("create database " + name)
        try:
            modules = ["evals.audit", "evals.scenarios"]
            if "--live" in sys.argv:
                # live_smoke loads the local key in the child and uses synthetic messages only.
                modules = ["evals.live_smoke"]
                env.pop("GEMINI_API_KEY", None)
            if "--live-actions" in sys.argv:
                modules = ["evals.live_actions"]
                env.pop("GEMINI_API_KEY", None)
            if "--browser" in sys.argv:
                modules = ["evals.browser"]
            if "--scenarios" in sys.argv:
                modules = ["evals.scenarios"]
            if "--audit" in sys.argv:
                modules = ["evals.audit"]
            for split in ("baseline", "development", "holdout"):
                if "--" + split in sys.argv:
                    modules = ["evals.semantic"]
                    env["TWIGGY_SPLIT"] = split
            for module in modules:
                subprocess.run(
                    [sys.executable, "-B", "-m", module]
                    + (["--extended"] if module == "evals.live_smoke" else []),
                    env=env,
                    check=True,
                )
        finally:
            conn.exec_driver_sql("drop database " + name)


if __name__ == "__main__":
    main()
