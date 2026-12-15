---
name: proxmox-cluster-access
description: "User's home Proxmox cluster — node IPs, how to reach them, what runs where"
metadata:
  node_type: memory
  type: reference
  originSessionId: b627fa40-88f3-4db1-ba34-8274eb92522c
  modified: 2026-11-11T15:03:38.386Z
---

User's Proxmox VE 9 cluster (2 nodes + QDevice), reachable from their Windows PC by key-based SSH as root (`ssh root@<ip>`, no password needed).

- Node 1 / "main node": 10.10.10.196, hostname `DESKTOP-S4UTIC3`. i5-12600K, ASUS TUF B660M-PLUS WIFI D4, Secure Boot on by default. Guests: VM 100 pihole, VM 102, VM 105 nas (passthrough disks, no guest agent, ignores ACPI shutdown — must be shut down from its own web UI at 10.10.10.178), CT 104 qbittorrent, CT 106 noc. CT 106 "noc" is the user's Home NOC dashboard (uvicorn app in /opt/noc, http://10.10.10.20:8080, alert history in /var/lib/noc/alerts.jsonl). ntopng, ClickHouse, Redis and the rest of the ntop suite were fully removed from the host on 2026-11-11 at the user's request.
- Node 2: 10.10.10.21, hostname `pve-laptop`.
- Storage `NAS_1` is NFS served by the nas VM itself (10.10.10.178); unmount it on the host before rebooting node 1 or shutdown can hang.

As of 2026-11-10: memtest86+ showed the 16 GB Patriot DIMM in node 1 is faulty (single-bit flips; a second stick the user tried also failed). Node 1 now runs on 16 GB (2x 8 GB ADATA), so guests were resized to fit: nas 6 GB, pihole 4 GB (balloon min 2 GB), VM 102 512 MB, CT 104 2 GB, CT 106 1 GB; host swappiness 10. Keep total guest RAM within ~12 GB unless the user says RAM was added.
