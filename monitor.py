#!/usr/bin/env python3
"""Small, local-first network service monitoring lab (Python standard library)."""
import argparse
import csv
import html
import ipaddress
import os
import json
import re
import shutil
import socket
import sqlite3
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    id INTEGER PRIMARY KEY, ts TEXT NOT NULL, name TEXT NOT NULL,
    kind TEXT NOT NULL, host TEXT NOT NULL, port INTEGER,
    status TEXT NOT NULL CHECK(status IN ('UP','DOWN','UNKNOWN')),
    latency_ms REAL, loss_pct REAL, detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS readings_name_id ON readings(name, id);
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, opened_at TEXT NOT NULL,
    closed_at TEXT, cause TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_incident
    ON incidents(name) WHERE closed_at IS NULL;
"""


@dataclass(frozen=True)
class Target:
    name: str
    kind: str
    host: str
    port: int | None = None


@dataclass(frozen=True)
class Result:
    status: str
    latency_ms: float | None = None
    loss_pct: float | None = None
    detail: str = ""


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def valid_host(host):
    if not isinstance(host, str) or not host or host.startswith("-"):
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return len(host) <= 253 and all(
            re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
            for label in host.rstrip(".").split(".")
        )


def load_targets(path):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw:
        raise ValueError("Config must contain a nonempty list of targets.")
    targets = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Each target must be an object.")
        name, kind, host = (item.get(k) for k in ("name", "kind", "host"))
        port = item.get("port")
        if not isinstance(name, str) or not name.strip() or name in seen:
            raise ValueError("Target names must be nonempty and unique.")
        if kind not in ("ping", "tcp", "dns") or not valid_host(host):
            raise ValueError(f"Invalid check type or hostname: {name}")
        if kind == "tcp":
            if type(port) is not int or not 1 <= port <= 65535:
                raise ValueError(f"Invalid TCP port: {name}")
        elif port is not None:
            raise ValueError(f"Port only applies to TCP checks: {name}")
        seen.add(name)
        targets.append(Target(name, kind, host, port))
    return targets


def parse_ping(output):
    """Supports the common Linux iputils and macOS/BSD summary formats."""
    loss = re.search(r"([0-9.]+)%\s+packet loss", output)
    if not loss:
        return Result("UNKNOWN", detail="No packet-loss summary returned")
    loss_pct = float(loss.group(1))
    if not 0 <= loss_pct <= 100:
        return Result("UNKNOWN", detail="Invalid packet-loss summary")
    rtt = re.search(
        r"=\s*([0-9.]+)/([0-9.]+)/([0-9.]+)/([0-9.]+)\s*ms", output
    )
    return Result(
        "DOWN" if loss_pct == 100 else "UP",
        float(rtt.group(2)) if rtt else None,
        loss_pct,
        "No ICMP replies" if loss_pct == 100 else "ICMP replies received",
    )


def check(target):
    started = time.perf_counter()
    if target.kind == "ping":
        executable = shutil.which("ping")
        if executable is None:
            return Result("UNKNOWN", detail="ping utility not installed")
        try:
            run = subprocess.run(
                [executable, "-c", "3", target.host],
                capture_output=True, text=True, timeout=10,
                env={**os.environ, "LC_ALL": "C"},
            )
            outcome = parse_ping(run.stdout + "\n" + run.stderr)
            return outcome
        except (OSError, subprocess.TimeoutExpired) as exc:
            return Result("UNKNOWN", detail=f"Ping check could not finish: {exc}")
    try:
        if target.kind == "tcp":
            with socket.create_connection((target.host, target.port), timeout=3):
                pass
            detail = "TCP connection established"
        elif target.kind == "dns":
            addresses = sorted({entry[4][0] for entry in socket.getaddrinfo(
                target.host, None, type=socket.SOCK_STREAM
            )})
            detail = "Resolved: " + ", ".join(addresses)
        else:
            return Result("UNKNOWN", detail="Unsupported check")
        return Result("UP", round((time.perf_counter() - started) * 1000, 2), detail=detail)
    except OSError as exc:
        return Result("DOWN", detail=f"{type(exc).__name__}: {exc}")


def connect_db(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    return db


def record(db, target, result):
    timestamp = utc_now()
    with db:
        db.execute(
            """INSERT INTO readings
               (ts,name,kind,host,port,status,latency_ms,loss_pct,detail)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (timestamp, target.name, target.kind, target.host, target.port,
             result.status, result.latency_ms, result.loss_pct, result.detail),
        )
        if result.status == "DOWN":
            db.execute(
                """INSERT OR IGNORE INTO incidents(name,opened_at,cause)
                   VALUES(?,?,?)""",
                (target.name, timestamp, result.detail),
            )
        elif result.status == "UP":
            db.execute(
                "UPDATE incidents SET closed_at=? WHERE name=? AND closed_at IS NULL",
                (timestamp, target.name),
            )
    return timestamp


def run_once(db, targets):
    results = []
    for target in targets:
        result = check(target)
        timestamp = record(db, target, result)
        print(f"{timestamp}  {result.status:7} {target.name}: {result.detail}", flush=True)
        results.append(result)
    return results


def latest(db):
    return db.execute(
        """SELECT r.* FROM readings r
           JOIN (SELECT name, MAX(id) AS id FROM readings GROUP BY name) m
           ON r.id=m.id ORDER BY r.name"""
    ).fetchall()


def dashboard(db):
    rows = latest(db)
    incidents = db.execute(
        "SELECT * FROM incidents ORDER BY closed_at IS NOT NULL, id DESC LIMIT 100"
    ).fetchall()
    open_count = db.execute("SELECT COUNT(*) FROM incidents WHERE closed_at IS NULL").fetchone()[0]
    counts = {status: sum(r["status"] == status for r in rows) for status in ("UP", "DOWN", "UNKNOWN")}

    def e(value):
        return html.escape(str(value if value is not None else "—"))

    def metric(value, unit):
        return "—" if value is None else f"{value:.2f} {unit}"

    readings = "".join(
        f'<tr><td><strong>{e(r["name"])}</strong><small>{e(r["host"])}{":" + str(r["port"]) if r["port"] else ""}</small></td>'
        f'<td>{e(r["kind"].upper())}</td><td><span class="pill {r["status"].lower()}">{e(r["status"])}</span></td>'
        f'<td>{metric(r["latency_ms"], "ms")}</td><td>{metric(r["loss_pct"], "%")}</td>'
        f'<td>{e(r["ts"])}</td><td>{e(r["detail"])}</td></tr>'
        for r in rows
    ) or '<tr><td colspan="7">No checks recorded. Run a monitoring cycle first.</td></tr>'
    incident_rows = "".join(
        f'<tr><td>{e(r["name"])}</td><td><span class="pill {"down" if r["closed_at"] is None else "up"}">'
        f'{"OPEN" if r["closed_at"] is None else "RESOLVED"}</span></td>'
        f'<td>{e(r["opened_at"])}</td><td>{e(r["closed_at"])}</td><td>{e(r["cause"])}</td></tr>'
        for r in incidents
    ) or '<tr><td colspan="5">No incidents recorded.</td></tr>'
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Network Health Monitor</title><meta name="color-scheme" content="light">
<style>
*{{box-sizing:border-box}} body{{margin:0;background:#f4f6f9;color:#182735;font:15px/1.5 system-ui,sans-serif}}
header{{background:#132a41;color:#fff;padding:26px 5%}} h1{{margin:0;font-size:25px}} header p{{margin:5px 0 0;color:#cbd7e4}}
main{{max-width:1250px;margin:0 auto;padding:25px 4%}} .stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:12px}}
.stat,section{{background:white;border:1px solid #dce3ea;border-radius:10px;padding:18px}} .stat b{{display:block;font-size:30px}}
.stat span,small{{color:#5b6b79}} section{{margin-top:22px}} h2{{font-size:18px;margin:0 0 13px}}
.scroll{{overflow-x:auto}} table{{border-collapse:collapse;width:100%;text-align:left;font-size:13px}} th,td{{padding:11px 10px;border-bottom:1px solid #e4e9ef;vertical-align:top}}
th{{background:#edf1f5;font-weight:650;white-space:nowrap}} small{{display:block}} .pill{{display:inline-block;padding:3px 8px;border-radius:12px;font-size:12px;font-weight:700;white-space:nowrap}}
.up{{background:#dbf4e6;color:#11623b}} .down{{background:#ffe4e4;color:#9b2525}} .unknown{{background:#fdecce;color:#80500d}}
footer{{color:#5b6b79;font-size:12px;margin:20px 0}} a{{color:#236297}}
</style></head><body><header><h1>Network Health Monitor</h1>
<p>Local monitoring · Latest observed check results</p></header><main>
<div class="stats"><div class="stat"><span>Targets observed</span><b>{len(rows)}</b></div>
<div class="stat"><span>UP</span><b>{counts['UP']}</b></div>
<div class="stat"><span>DOWN</span><b>{counts['DOWN']}</b></div>
<div class="stat"><span>UNKNOWN</span><b>{counts['UNKNOWN']}</b></div>
<div class="stat"><span>Open incidents</span><b>{open_count}</b></div></div>
<section><h2>Latest checks</h2><div class="scroll"><table><thead><tr><th>Target</th><th>Check</th><th>Status</th><th>Time / RTT</th><th>Loss</th><th>Checked at (UTC)</th><th>Detail</th></tr></thead><tbody>{readings}</tbody></table></div></section>
<section><h2>Recent incidents</h2><div class="scroll"><table><thead><tr><th>Target</th><th>Status</th><th>Opened (UTC)</th><th>Resolved (UTC)</th><th>Initial finding</th></tr></thead><tbody>{incident_rows}</tbody></table></div></section>
<footer>ICMP loss and RTT only apply to ping. TCP/DNS time is elapsed check time. UP is not proof an entire device or application is healthy. Refresh manually for updates. All timestamps UTC.</footer></main></body></html>"""


def handler_for(db_path):
    class DashboardHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if urlsplit(self.path).path != "/":
                self.send_error(404)
                return
            db = connect_db(db_path)
            try:
                body = dashboard(db).encode("utf-8")
            finally:
                db.close()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    return DashboardHandler


def export(db, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for table in ("readings", "incidents"):
        cursor = db.execute(f"SELECT * FROM {table} ORDER BY id")
        with (directory / f"{table}.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([d[0] for d in cursor.description])
            # Prevent spreadsheet formula interpretation of untrusted text cells.
            writer.writerows([
                "'" + val if isinstance(val, str) and val.startswith(("=", "+", "-", "@", "\t", "\r")) else val
                for val in row
            ] for row in cursor)
    (directory / "dashboard.html").write_text(dashboard(db), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--db", default="data/monitor.sqlite3")
    subs = parser.add_subparsers(dest="command", required=True)
    subs.add_parser("once", help="Run a single monitoring cycle")
    watch = subs.add_parser("watch", help="Repeat monitoring cycles until Ctrl+C")
    watch.add_argument("--interval", type=float, default=30)
    serve = subs.add_parser("serve", help="Serve the local dashboard")
    serve.add_argument("--port", type=int, default=8080)
    report = subs.add_parser("export", help="Export CSV and an HTML snapshot")
    report.add_argument("--out", default="reports")
    args = parser.parse_args()
    if args.command == "watch" and not 1 <= args.interval <= 86400:
        parser.error("Interval must be between 1 and 86400 seconds.")
    if args.command == "serve" and not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535.")
    try:
        if args.command == "serve":
            initial = connect_db(args.db)
            initial.close()
            with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(args.db)) as server:
                print(f"Dashboard: http://127.0.0.1:{args.port}", flush=True)
                server.serve_forever()
        else:
            db = connect_db(args.db)
            try:
                if args.command == "export":
                    export(db, args.out)
                    print(f"Reports written to {args.out}")
                else:
                    targets = load_targets(args.config)
                    while True:
                        run_once(db, targets)
                        if args.command == "once":
                            break
                        time.sleep(args.interval)
            finally:
                db.close()
    except KeyboardInterrupt:
        print("\nStopped.")
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
