import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from urllib.request import urlopen

from monitor import (
    Result, Target, check, connect_db, dashboard, export, handler_for,
    load_targets, parse_ping, record,
)


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "test.sqlite3"
        self.db = connect_db(self.path)
        self.addCleanup(self.db.close)
        self.target = Target("Test service", "tcp", "127.0.0.1", 12345)

    def test_ping_linux_summary(self):
        r = parse_ping("3 packets transmitted, 3 received, 0% packet loss\nrtt min/avg/max/mdev = 0.010/0.025/0.040/0.012 ms")
        self.assertEqual((r.status, r.latency_ms, r.loss_pct), ("UP", .025, 0))

    def test_ping_macos_partial_loss(self):
        r = parse_ping("3 packets transmitted, 2 packets received, 33.3% packet loss\nround-trip min/avg/max/stddev = 1.0/2.0/3.0/1.0 ms")
        self.assertEqual((r.status, r.latency_ms, r.loss_pct), ("UP", 2.0, 33.3))

    def test_ping_failure_and_missing_summary(self):
        self.assertEqual(parse_ping("100% packet loss").status, "DOWN")
        self.assertEqual(parse_ping("permission denied").status, "UNKNOWN")

    def test_ping_missing_utility(self):
        with patch("monitor.shutil.which", return_value=None):
            self.assertEqual(check(Target("ICMP", "ping", "127.0.0.1")).status, "UNKNOWN")

    def test_real_dns_localhost(self):
        r = check(Target("DNS", "dns", "localhost"))
        self.assertEqual(r.status, "UP")
        self.assertIn("Resolved:", r.detail)

    def test_real_tcp_service_and_closed_port(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
            server.bind(("127.0.0.1", 0))
            port = server.getsockname()[1]
            server.listen()
            target = Target("TCP", "tcp", "127.0.0.1", port)
            self.assertEqual(check(target).status, "UP")
        self.assertEqual(check(target).status, "DOWN")

    def test_incident_lifecycle(self):
        for status in ["UP", "DOWN", "DOWN", "UNKNOWN"]:
            record(self.db, self.target, Result(status))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM incidents").fetchone()[0], 1)
        self.assertIsNone(self.db.execute("SELECT closed_at FROM incidents").fetchone()[0])
        record(self.db, self.target, Result("UP"))
        self.assertIsNotNone(self.db.execute("SELECT closed_at FROM incidents").fetchone()[0])
        record(self.db, self.target, Result("DOWN"))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM incidents").fetchone()[0], 2)

    def test_unknown_does_not_open_incident(self):
        record(self.db, self.target, Result("UNKNOWN"))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM incidents").fetchone()[0], 0)

    def test_invalid_config(self):
        path = Path(self.temp.name) / "config.json"
        for item in [
            {"name": "x", "kind": "ping", "host": "-c"},
            {"name": "x", "kind": "tcp", "host": "localhost", "port": 99999},
            {"name": "x", "kind": "other", "host": "localhost"},
        ]:
            path.write_text(json.dumps([item]))
            with self.assertRaises(ValueError):
                load_targets(path)

    def test_valid_config(self):
        path = Path(self.temp.name) / "config.json"
        path.write_text(json.dumps([{"name": "test", "kind": "tcp", "host": "localhost", "port": 8000}]))
        self.assertEqual(load_targets(path), [Target("test", "tcp", "localhost", 8000)])

    def test_dashboard_escaping_and_export(self):
        target = Target("<script>test</script>", "dns", "localhost")
        record(self.db, target, Result("DOWN", detail="=test"))
        page = dashboard(self.db)
        self.assertIn("&lt;script&gt;test&lt;/script&gt;", page)
        self.assertNotIn("<script>test</script>", page)
        directory = Path(self.temp.name) / "report"
        export(self.db, directory)
        self.assertIn("'=test", (directory / "readings.csv").read_text())
        self.assertIn("opened_at", (directory / "incidents.csv").read_text())
        self.assertIn("Network Health Monitor", (directory / "dashboard.html").read_text())

    def test_real_http_dashboard(self):
        record(self.db, self.target, Result("UP"))
        with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(self.path)) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urlopen(f"http://127.0.0.1:{server.server_port}/", timeout=5) as response:
                    self.assertEqual(response.status, 200)
                    self.assertIn("Test service", response.read().decode())
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
