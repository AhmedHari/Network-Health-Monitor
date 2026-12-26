# Independent NOC assignment

**Scenario:** You are handling a junior NOC shift. A local test service has stopped accepting connections. You need to confirm the symptom, capture evidence, report the incident, and verify recovery without claiming an unconfirmed root cause.

## Tasks

1. Run the automated tests and controlled demo using the README.
2. Start the local HTTP server, monitor, and dashboard in three terminal windows.
3. Verify the TCP check on port 8000. Also verify ICMP results on your Mac using `ping -c 3 127.0.0.1`. Compare the average RTT and loss with a normal monitoring cycle (measurements need not be identical).
4. Predict what will happen if you stop the test HTTP server, before stopping it.
5. Stop only your test HTTP server. Verify DOWN, the connection error, and that exactly one incident stays open over two failed monitoring cycles. Record the timestamp and evidence.
6. Restart the test HTTP server. Verify UP and incident closure.
7. Export the results. Record what is known, what is suspected, and the next action if recovery fails.
8. Make one independent improvement: add a second local test service on a different port and a corresponding TCP check. Demonstrate that stopping one does not mark the other DOWN. Do not monitor any unauthorized host.

## Incident report template

- Incident title:
- Affected check and endpoint:
- Detection time (UTC):
- Observed symptoms:
- Tests and findings:
- Confirmed cause (or unknown):
- Recovery action:
- Recovery verification time (UTC):
- Follow-up recommendation:
- Evidence filenames:

## Assessment (10 points)

| Evidence | Points |
| --- | ---: |
| All automated tests run and recorded | 1 |
| Local service, monitor, dashboard successfully running | 2 |
| Live ICMP output and correct interpretation | 1 |
| Outage detection and one incident across repeated failures | 2 |
| Recovery verified and reports exported | 2 |
| Independent second service/config and explanation | 2 |

If ICMP is unavailable, record precisely why; the ICMP practical objective remains pending. This lab is complete only after your own evidence is reviewed. Screenshots and exported reports should be from your own run and should contain no private company data.

## Technical interview questions

1. Does a successful ping prove that a web application is available? Why?
2. Why can a TCP connection be refused when a device is reachable?
3. Why is UNKNOWN different from DOWN?
4. How do you prevent repeated failures creating duplicate incidents?
5. How would you avoid alert storms if a core switch fails?
6. If hostname resolution fails but a connection by IP succeeds, what would you investigate?

## Suggested CV bullet after successful personal validation

"Configured and validated a Python-based network monitoring lab with ICMP/TCP reachability checks, hostname resolution, SQLite incident tracking, and a local reporting dashboard; reproduced service failure and recovery and documented troubleshooting evidence."

If live ICMP is not verified, omit it from the list of personally validated features. Do not claim professional NOC experience or independent authorship of the generated implementation.
