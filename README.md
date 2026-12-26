# Network Health Monitor

A lightweight network-service monitoring and incident-tracking lab for a small IT operations team. It checks configured endpoints, stores measurements in SQLite, tracks outages and recoveries, and exposes a local status dashboard. This is a learning/portfolio prototype, not a production NMS.

## What it does

| Check | Signal | Interpretation |
| --- | --- | --- |
| ICMP ping | Average round-trip time and packet loss across three probes | Reachability through ICMP; lack of replies does not prove a device is offline |
| TCP | Connection result and elapsed time | Whether a specified TCP port accepts connections; not full application health |
| Hostname resolution | OS resolver result and elapsed time | Whether a name resolves through the local resolver; may use cache or hosts file |
| Incidents | First observed DOWN and subsequent UP | Opens one incident per target and closes it on observed recovery |
| Reports | CSV + HTML | Measurement history, incident history and current snapshot |

A check that cannot run (for example, a missing ping command) is **UNKNOWN**, not DOWN. An UNKNOWN reading neither creates nor resolves an outage. A DOWN reading opens an incident even if it is the first observation of that check. Repeated DOWN readings do not create duplicate incidents.

## Architecture

```mermaid
flowchart LR
    A[JSON target config] --> B[Python check runner]
    B --> C[ICMP / TCP / hostname resolution]
    C --> B
    B --> D[(SQLite)]
    D --> E[Incident history]
    D --> F[Local HTTP dashboard]
    D --> G[CSV / HTML export]
    E --> F
```

The runner probes only configured targets; the dashboard reads existing observations and does not initiate checks. Check names are unique monitoring identities, not discovery or asset IDs.

## Requirements

- Python 3.10 or newer (no pip dependencies).
- macOS or Linux with the system ping utility for live ICMP checks.
- Permission to monitor any non-loopback host configured.
- A terminal and web browser.

The included configuration targets loopback only. The dashboard binds to `127.0.0.1`; it is not exposed to other machines. Do not bind or expose it publicly, or configure targets you are not authorized to monitor.

## Quick start

After extracting the ZIP, open a terminal in the project directory.

```bash
python3 --version
python3 -m unittest discover -s tests -v
python3 demo.py
```

The demo starts a real local TCP listener on an available port, closes it, observes two failed checks, then restores it. It verifies that one incident was opened and resolved, and exports its real measurements under `reports/demo/`. The demo uses a temporary database and does not change the normal monitor database.

Open `reports/demo/dashboard.html` in a browser for the resulting static snapshot.

## Monitor a live local service

Open three terminal windows at the project directory.

**Terminal 1 — test service** (serve a new empty directory, not personal files):

```bash
mkdir -p data/lab-web
python3 -m http.server 8000 --bind 127.0.0.1 --directory data/lab-web
```

**Terminal 2 — check runner:**

```bash
python3 monitor.py watch --interval 10
```

**Terminal 3 — local dashboard:**

```bash
python3 monitor.py serve --port 8080
```

Open http://127.0.0.1:8080 and refresh after each cycle. The three default targets are loopback ICMP, localhost name resolution and the local TCP port 8000.

Stop Terminal 1 with Ctrl+C, wait for a full check cycle, and refresh the dashboard. A DOWN result and open incident should appear for the lab web service. Restart the same command, wait for another check, and refresh. The incident should be resolved. Other checks should stay independent.

Stop the monitoring runner and dashboard using Ctrl+C when finished. If a port is already in use, choose another unused local port and update the corresponding command/config. Do not stop a service you do not own.

## Configuration and reports

Edit `config.json` to add explicitly authorized targets. A TCP check requires an integer port from 1 through 65535; ping and dns checks do not use a port.

```json
[
  {"name": "Example local service", "kind": "tcp", "host": "127.0.0.1", "port": 8000}
]
```

```bash
python3 monitor.py once
python3 monitor.py watch --interval 30
python3 monitor.py export --out reports
```

Custom config and database paths go before the command:

```bash
python3 monitor.py --config config.json --db data/my-lab.sqlite3 once
python3 monitor.py --db data/my-lab.sqlite3 serve
python3 monitor.py --db data/my-lab.sqlite3 export --out reports/my-lab
```

Reports include readings.csv, incidents.csv and dashboard.html. Times are UTC, and latency is expressed in milliseconds. Use a distinct target name or new database after changing the endpoint behind an identity. Old observations remain in the database and dashboard until you switch databases; keep evidence before resetting the lab.

## Verification

Included evidence is from an automated implementation/verification run, not a claimed employer or production deployment:

- 12 automated tests passed, including real loopback TCP connections, local hostname resolution, a real HTTP dashboard response, database incidents, config validation, HTML escaping and CSV export.
- A controlled outage was detected twice, resulted in one incident, and was resolved after the listener restarted.
- The execution environment did not include the ping executable. ICMP parsing was tested using Linux and macOS-format fixtures, and missing-ping handling was tested; **live ICMP has not yet been verified**.
- All network checks in the evidence were local. No external network devices or production infrastructure were tested.

See `evidence/test-results.txt`, `evidence/controlled-lab.txt`, and the actual exported reports in `evidence/controlled-lab/`. The snapshot reflects the final recovered state. It is not a live dashboard or screenshot of a company network. The automated failure/recovery sequence occurs in milliseconds; it is not an SLA measurement.

## Design trade-offs and limits

This version uses only the standard library, one sequential check runner, SQLite and a read-only local web interface. No SNMP, NetFlow, email alerts, authentication, automatic device discovery or cloud hosting are included. It is designed for a small lab and has no production security or scalability guarantees.

- TCP success alone does not validate HTTP requests, application behavior, or authentication.
- Hostname checks use the system resolver; they do not independently test a particular DNS server. Resolver delays depend on OS settings.
- Ping measures only three samples, and loss estimates are not long-term statistics. Firewalls may block ICMP while other services are healthy.
- The 3-second TCP timeout applies to individual socket connection attempts; resolution and multiple addresses can increase elapsed time. Ping has a 10-second subprocess limit.
- One failed check opens an incident immediately; there is no flapping suppression or multi-check confirmation. UNKNOWN does not close incidents.
- The runner sleeps after each cycle; the configured interval is not an exact sampling period. It does not run checks when stopped. Use the displayed timestamps to identify stale measurements.
- Reports represent observations, not exact outage boundaries or verified root causes. The dashboard does not automatically refresh. SQLite history is not automatically pruned.
- Only the common macOS/Linux ping output formats are supported. A missing tool or unreadable result produces UNKNOWN. Validation to date is in the included lab environment, not on physical macOS hardware.

## Repository layout

```text
monitor.py              Check runner, SQLite storage, CLI, dashboard and reports
demo.py                 Controlled live outage/recovery experiment
config.json             Default local-only monitoring targets
tests/test_monitor.py   Automated tests
LAB.md                  Independent workplace exercise and assessment
evidence/               Actual test output and controlled lab reports
.github/workflows/      Optional CI test definition
```

## Next engineering improvements

Add consecutive-failure alert thresholds, an HTTP response check, exportable availability estimates with explicit sampling limitations, and lab SNMP monitoring. Validate against an authorized virtual network before discussing enterprise deployment.

## Portfolio use

Run the lab yourself, make an independently tested change, record your own observations, and be ready to explain the difference between ICMP reachability, TCP service readiness, and application health. This repository is an AI-assisted starting implementation; describe your own contributions accurately. Do not publish private IP addresses, real company logs, credentials, or unsupported claims of production experience.
