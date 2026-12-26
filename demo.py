"""Reproducible controlled outage: real TCP listener, down, then back up."""
import argparse
import socket
import tempfile
from pathlib import Path

from monitor import Target, connect_db, export, run_once


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="reports/demo")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        db = connect_db(Path(tmp) / "demo.sqlite3")
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen()
        target = Target("Controlled TCP listener", "tcp", "127.0.0.1", port)
        try:
            run_once(db, [
                Target("Loopback ICMP", "ping", "127.0.0.1"),
                Target("Local hostname resolution", "dns", "localhost"),
            ])
            print("\n1. Local TCP listener running")
            assert run_once(db, [target])[0].status == "UP"
            listener.close()
            print("\n2. Listener stopped (controlled failure)")
            assert run_once(db, [target])[0].status == "DOWN"
            assert run_once(db, [target])[0].status == "DOWN"
            assert db.execute("SELECT COUNT(*) FROM incidents WHERE name=? AND closed_at IS NULL", (target.name,)).fetchone()[0] == 1
            print("\n3. Listener restarted (recovery)")
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", port))
            listener.listen()
            assert run_once(db, [target])[0].status == "UP"
            incident = db.execute("SELECT * FROM incidents WHERE name=?", (target.name,)).fetchone()
            assert incident["closed_at"] is not None
            assert db.execute("SELECT COUNT(*) FROM incidents WHERE name=?", (target.name,)).fetchone()[0] == 1
            export(db, args.out)
            print("\nPASS: detected outage, deduplicated incident, observed recovery.")
            print(f"Actual CSV and HTML evidence: {args.out}")
        finally:
            listener.close()
            db.close()


if __name__ == "__main__":
    main()
