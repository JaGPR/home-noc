---
name: dev-rules-testing
description: "User's dev rules for all code work - unit test every change, data-driven tests (ddt), plus integration tests against the real system"
metadata:
  node_type: memory
  type: feedback
  originSessionId: 9c1637aa-ba79-40a0-9c60-80ac54039057
  modified: 2026-10-24T03:46:18.455Z
---

When writing code for the user (home-noc, openwrt-galachip LuCI apps, router/ONT tooling):
1. Test each and every piece of code with unit tests.
2. Follow DDT: data-driven tests (Python `ddt` style: @ddt / @data / @unpack, one test body over a table of cases).
3. Add integration tests too: exercise the change on the real target (live NOC, router, G7 ONT) end to end, not only with stubs. Read-only or reverted afterwards; never leave staged/applied test changes behind.

**Why:** rules 1-2 stated 2026-10-24 (NOC mobile work); rule 3 added the same day ("from next time also add integration testing as well into your list").

**How to apply:** for every change, write unit + integration tests as case tables, run them, include a mutation/deliberate-breakage check where cheap, and report results before calling the work done. Related: [[home-network-topology]].
