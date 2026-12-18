# Claude memory notes

Unedited copy of the memory notes Claude keeps about this home network and the NOC (synced 2026-12-18).

- [Airtel public IP / CGNAT](airtel-public-ip-cgnat.md) - reconnects now give CGNAT; IP request and MAC change fail; don't reconnect sessions casually
- [Airtel throttle watch](airtel-throttle-watch.md) — hourly per-session speed log on NOC; user observing, no reconnects
- [Dev rules: unit + DDT + integration tests](dev-rules-testing.md) — every change: data-driven unit tests and integration tests on the real target
- [G7 DDM: status_public TODO (parked)](g7-ddm-status-public-todo.md) — upstream renamed public omci.agent status; fix only when user asks
- [CI repro gotchas](ci-repro-gotchas.md) — no gh; reproduce Ubuntu/UTC CI in WSL with --target libs and a port-0 workaround
- [HPSEBL meter + NOC Energy tab](hpsebl-meter-noc.md) — app API flow, Energy tab on CT 106; 2026-12-18 SOAP time-out fix and CI fix
- [Home network topology](home-network-topology.md) — LAN layout, router multi-WAN, Proxmox VMs, Pi-hole HA, access status
- [NOC command center](network-dashboard-plan.md) — CT 106 at 10.10.10.20:8080, what's built, untested actions, next phases
- [Network work rules](network-work-rules.md) — read-only while user works, never restart PPPoE, always update network notes
- [Proxmox cluster access](proxmox-cluster-access.md) — node IPs, root SSH, guests, NAS shutdown quirk, RAM fault found 2026-11-10
- [YouTube latency diagnosis 2026-12-16](youtube-latency-diagnosis-2026-12-16.md) — MTU ruled out; wan7/wan8 throttled; multi-IP balancing + slow Pi-hole misses suspected
