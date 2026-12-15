---
name: airtel-throttle-watch
description: Airtel per-PPPoE-session throttling under observation; NOC speedwatch cron collects history; user wants no reconnect yet
metadata:
  node_type: memory
  type: project
  originSessionId: 9c1637aa-ba79-40a0-9c60-80ac54039057
  modified: 2026-10-25T19:39:31.896Z
---

On 2026-10-26 ~00:30 IST Airtel throttled PPPoE session wan3 to ~39 Mbps (others 300-425). The user chose NOT to reconnect it: "lets see how many throttles and when".

The NOC (CT 106) runs /opt/noc/speedwatch.py hourly at :07 via /etc/cron.d/noc-speedwatch. It sends Telegram alerts on slow/recovered transitions. History is in /var/lib/noc/speedwatch.jsonl and alert state in /var/lib/noc/speedwatch.json. The source is home-noc app/speedwatch.py.

**Why:** the user wants to see the pattern (how often, which sessions, what times) before acting.

**How to apply:** when asked about Airtel speed or throttling, summarise speedwatch.jsonl (slow sessions per hour and duration). Don't reconnect sessions unless the user asks. Related: [[dev-rules-testing]].
