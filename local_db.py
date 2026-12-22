"""Provision a separate loopback PostgreSQL cluster using installed binaries."""

import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
HOME = ROOT / ".local"
DATA = HOME / "postgres"
ENV = HOME / "database.env"
PORT = "55439"


def ensure_db(stop=False):
    load_dotenv(ROOT / ".env")
    if os.getenv("DATABASE_URL") and not stop:
        return
    binary = shutil.which("initdb")
    directory = (
        Path(binary).parent
        if binary
        else Path(os.getenv("PG_BIN", r"C:\Program Files\PostgreSQL\17\bin"))
    )

    def pg(cmd, *args, check=True):
        exe = directory / (cmd + (".exe" if os.name == "nt" else ""))
        return subprocess.run(
            [exe, *args],
            check=check,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    if stop:
        pg("pg_ctl", "-D", DATA, "stop", "-m", "fast")
        return
    HOME.mkdir(mode=0o700, exist_ok=True)
    if not (DATA / "PG_VERSION").exists():
        if not ENV.exists():
            with ENV.open("x") as file:
                file.write(
                    f"DATABASE_URL=postgresql+psycopg2://twiggy:{secrets.token_urlsafe(32)}@127.0.0.1:{PORT}/postgres\n"
                )
            ENV.chmod(0o600)
        password = ENV.read_text().split("twiggy:", 1)[1].split("@")[0]
        pwfile = HOME / "init-password"
        pwfile.write_text(password + "\n", encoding="ascii")
        pwfile.chmod(0o600)
        try:
            pg(
                "initdb",
                "-D",
                DATA,
                "--no-locale",
                "-E",
                "UTF8",
                "-A",
                "scram-sha-256",
                "-U",
                "twiggy",
                "--pwfile",
                pwfile,
            )
        finally:
            pwfile.unlink(missing_ok=True)
    load_dotenv(ENV)
    # Windows pg_ctl status can miss a server started by another process token.
    # Connect with the private credentials before trying to start the cluster.
    from sqlalchemy import create_engine
    from sqlalchemy.exc import OperationalError

    engine = create_engine(
        os.environ["DATABASE_URL"], connect_args={"connect_timeout": 3}
    )
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("select 1")
        return
    except OperationalError:
        pass
    finally:
        engine.dispose()
    pg(
        "pg_ctl",
        "-D",
        DATA,
        "-l",
        HOME / "postgres.log",
        "-o",
        f"-h 127.0.0.1 -p {PORT}",
        "-w",
        "start",
    )


if __name__ == "__main__":
    ensure_db("--stop" in sys.argv)
