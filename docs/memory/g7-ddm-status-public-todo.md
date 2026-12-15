---
name: g7-ddm-status-public-todo
description: "Pending (parked by user 2026-10-24) - make luci-app-g7-ddm work with upstream galachip's omci.agent status_public API"
metadata:
  node_type: memory
  type: project
  originSessionId: 9c1637aa-ba79-40a0-9c60-80ac54039057
  modified: 2026-10-24T13:33:51.307Z
---

Parked TODO for luci-app-g7-ddm (C:\Users\prabh\code\luci-app-g7-ddm, GitHub JaGPR/luci-app-g7-ddm). User said on 2026-10-24 "keep that noted, will work later on that". Do not start until they ask.

Upstream AliLostInTheDark/openwrt-galachip (branch xz000-g7-wip, rewritten 2026-10-24) changed the unauthenticated ACL (luci-app-omci omci-public.json): `omci.agent status` -> `omci.agent status_public` (serial masked to 4 chars + ********). Also xpon.public now returns ddm.alarms as an OPTICAL_FRONTEND_ALARM bitmap number instead of the raw SFF flag word (parse.awk only passes it through as module_alarms).

Impact: on a G7 flashed with the new firmware, the DDM's no-login mode loses GPON state / ONU-ID / OLT profile (optics still work). Login mode is unaffected because it calls `omci.agent status` with a session. The user's G7 (10.10.5.1) is still on the old firmware (no status_public) as of 2026-10-24.

Planned fix: in root/usr/libexec/rpcd/g7_ddm `status_request`, for the public session add `omci.agent status_public` to the batch alongside `status` (old firmware answers one, new firmware the other; rejected call returns Access denied). Make parse.awk use whichever reply has data. Add a fixture for the new firmware's public reply, plus DDT unit tests and router integration tests, then push. Follow [[dev-rules-testing]].
