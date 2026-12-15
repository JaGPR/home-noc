---
name: airtel-public-ip-cgnat
description: Airtel PPPoE public IPs are gone — as of 2026-12-16 ALL sessions are CGNAT (100.77.x+); requested-IP and new-MAC tests failed (2026-12-05)
metadata:
  node_type: memory
  type: project
  originSessionId: ec753b2a-9bb8-487d-b5ca-6ea20df1503f
  modified: 2026-12-04T21:29:36.290Z
---

2026-12-05 ~01:44 IST tests on wan7 (device wan.100mac1, MAC 6C:4F:89:E6:9F:AE), with the user's OK:
- Before: all 8 Airtel sessions (wan1-8) had public 122.173.112.240-251 from the 2026-12-04 19:07 boot. MACs per session are fixed in uci.
- Plain reconnect of wan7 (7 times): got CGNAT 100.77.52.x / 100.77.53.x every time, never public. wan7 lost its public .250 and stayed CGNAT (100.77.53.83).
- pppd_options "122.173.112.250:" (IPCP request): Airtel refused ("Peer refused to agree to our IP address").
- Different MAC (02:4F:89:E6:9F:B7): Airtel BRAS sent no PADO (4 timeouts) - likely only known MACs get answered.
- 01:53 repeat on wan8 (user asked): requested its own just-released .251 with "122.173.112.251: ipcp-accept-local" after a 2 s gap -> Airtel NAK'd, gave CGNAT 100.77.53.127. Option removed. Now wan1-6 public, wan7+wan8 CGNAT.
- 02:57 retry (1 h later, user asked): 3 plain reconnects each on wan7 and wan8 -> all CGNAT (100.77.86.41-247). wan1-6 still public and untouched. CGNAT persists at least 1 h; not a short cooldown.
- Config restored identical (backup /etc/config/network.bak-ipstest-20261205 on router).

**Why:** Airtel appears to now give new sessions CGNAT; existing public IPs survive only while sessions stay up.
**How to apply:** do NOT reconnect Airtel sessions or reboot the router casually; warn the user first that public IPs may be lost. A fixed public IP needs Airtel's paid static IP. Related: [[home-network-topology]], [[airtel-throttle-watch]].

**Update 2026-12-16 ~01:00 IST:** ALL Airtel sessions wan1-8 are now CGNAT (inner 100.77.251.x / 100.78.x / wan8 100.233.186.232 after a local restart at 00:56:57). The 122.173.112.x public IPs are gone. Each session exits via a different outside IPv4 (122.173.25-28.x seen via ipify) and a different IPv6 /128 in 2401:4900:1f32:8fff::/64. Details: [[youtube-latency-diagnosis-2026-12-16]].
