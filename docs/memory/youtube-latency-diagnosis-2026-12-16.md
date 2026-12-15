---
name: youtube-latency-diagnosis-2026-12-16
description: "Read-only diagnosis of slow YouTube/mobile loading 2026-12-16; MTU ruled out, wan7/wan8 throttled, per-connection multi-IP balancing suspected"
metadata:
  node_type: memory
  type: project
  originSessionId: a96c8b1e-3442-46c6-89b6-e2cd8de54d75
  modified: 2026-12-15T19:29:48.284Z
---

2026-12-16 ~01:00 IST read-only diagnosis (user was working, said: do NOT restart PPPoE or anything).

- MTU ruled out: PPPoE MTU 1480 on all Airtel sessions, IPv4 PMTUD works (DF 1452 ok, 1453 -> frag-needed from router), IPv6 1480 ok, fw4 mtu_fix clamps both directions, RA MTU 1480.
- No bufferbloat (ping 14-34 ms at ~680 Mbps down / ~170 up). No SQM (tc not installed). Router CPU 76% idle.
- Per-session speed: wan1-6 236-388 Mbps; wan7 and wan8 throttled ~36-41 Mbps (v4 and v6), still 14%/12% weight in 'balanced'. wan8 still throttled after a reconnect -> per-session/MAC throttle.
- All Airtel sessions now CGNAT (100.77.x/100.78.x/100.233.x), each with a different outside IPv4 (122.173.x) and IPv6 — public IPs from [[airtel-public-ip-cgnat]] are gone.
- Pi-hole (VM .11 holds VIP) uncached lookups 54-158 ms vs ~20 ms on 8.8.8.8/1.1.1.1.
- 00:56:57 wan8 was restarted locally (pppd signal 15 + hostapd "Reload all interfaces" same second, no config file changed) — NOT by Claude; a LuCI login from the user's PC happened at 00:51:51. Cause unconfirmed.

**Why:** user suspected MTU; evidence points elsewhere.
**How to apply:** suspected causes to test (only with user's OK): drop wan7/wan8 from balanced; pin YouTube/phone traffic to one WAN (user previously said no sticky mwan3 rules, so ask). Related: [[home-network-topology]], [[airtel-throttle-watch]].
