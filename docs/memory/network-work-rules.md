---
name: network-work-rules
description: "How the user wants network diagnosis done — read-only while they work, never restart PPPoE/WANs, always keep memory notes updated and mirrored to home-noc docs/memory"
metadata:
  node_type: memory
  type: feedback
  originSessionId: a96c8b1e-3442-46c6-89b6-e2cd8de54d75
  modified: 2026-12-15T19:34:27.364Z
---

1. While the user is working, diagnose read-only: never restart PPPoE sessions, interfaces, mwan3, firewall or the router (a drop cuts their work, and Airtel reconnects now come back CGNAT). Ask before any change, even "harmless" reloads.
2. Keep the memory "database" updated: after every network session, write the new state and findings into the notes ([[home-network-topology]], [[airtel-public-ip-cgnat]], [[airtel-throttle-watch]], dated diagnosis notes like [[youtube-latency-diagnosis-2026-12-16]]), and mark old facts as outdated instead of leaving them.
3. Mirror ALL memory notes, UNEDITED, to the public repo JaGPR/home-noc under docs/memory/ (local clone C:\Users\prabh\code\home-noc), with README.md as the index. User chose 2026-12-16 "do not sanitize, keep it as it is" after being warned it is public. First push e163675. Never put passwords/tokens in notes (none are). The daily publish task's privacy gate scans the whole repo and will flag docs/memory unless excluded.

**Why:** user said on 2026-12-16 "make sure I am working, so do not restart the pppoe connection or anything", "keep the database updated" and "update your complete memory to the homenoc github one too".
**How to apply:** start network tasks by reading these notes; end them by updating them, then copy them to home-noc docs/memory, commit and push.
