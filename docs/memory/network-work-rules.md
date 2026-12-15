---
name: network-work-rules
description: "How the user wants network diagnosis done — read-only while they work, never restart PPPoE/WANs, always keep memory notes updated with findings"
metadata:
  node_type: memory
  type: feedback
  originSessionId: a96c8b1e-3442-46c6-89b6-e2cd8de54d75
  modified: 2026-12-15T19:31:20.732Z
---

1. While the user is working, diagnose read-only: never restart PPPoE sessions, interfaces, mwan3, firewall or the router (a drop cuts their work, and Airtel reconnects now come back CGNAT). Ask before any change, even "harmless" reloads.
2. Keep the memory "database" updated: after every network session, write the new state and findings into the notes ([[home-network-topology]], [[airtel-public-ip-cgnat]], [[airtel-throttle-watch]], dated diagnosis notes like [[youtube-latency-diagnosis-2026-12-16]]), and mark old facts as outdated instead of leaving them.

**Why:** user said on 2026-12-16 "make sure I am working, so do not restart the pppoe connection or anything" and "keep the database updated".
**How to apply:** start network tasks by reading these notes; end them by updating them.
