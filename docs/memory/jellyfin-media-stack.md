---
name: jellyfin-media-stack
description: "Where Jellyfin runs (CT 107 on Proxmox node .196, 10.10.10.170), how to reach it, and its boot-time NFS failure mode"
metadata:
  node_type: memory
  type: project
  originSessionId: ec753b2a-9bb8-487d-b5ca-6ea20df1503f
  modified: 2026-12-04T20:02:43.163Z
---

Jellyfin = Docker container in Proxmox CT 107 "jellyfin" on node 1 (10.10.10.196), IP 10.10.10.170 (:8096), plus 10.10.11.4 on vmbr5 for NFS. My SSH key does NOT work on .170 directly; use `ssh root@10.10.10.196` then `pct exec 107 -- ...`. Stack: /opt/media-stack/docker-compose.yml (jellyfin, sonarr, radarr, prowlarr, jackett, warp, flaresolverr; host networking). RX 580 /dev/dri passed in.

Media comes from the NAS VM 105 over NFS (10.10.11.2:/volume2/Segate4TB/media -> /media, /volume1/downloads -> /mnt/nfs-downloads). docker.service has a drop-in with RequiresMountsFor=/media /mnt/nfs-downloads, so if the NAS isn't serving NFS at boot, the mounts time out (90 s) and Docker never starts; nothing retries. Seen 2026-12-04 after a node 1 boot: fixed by starting docker (`systemctl start docker` in CT 107), which remounts NFS.

Fix applied 2026-12-05 (not yet tested by a real reboot): node 1 startup order pihole 100 (1) -> noc 106 (2) -> VM 102 (3) -> nas 105 (4, up=240 s; Xpenology/Arc measured 140 s from VM start to nfsd on 2026-12-04) -> qbittorrent 104 (5) -> jellyfin 107 (6); CT 107 fstab NFS lines got x-systemd.mount-timeout=300 (backup /etc/fstab.bak-20261205).

qBittorrent CT 104 (10.10.10.106, WebUI :8095, qbittorrent-nox.service) also depends on the NAS: /mnt/nfs-downloads and /mnt/nfs-media (save + temp paths under /mnt/nfs-media/media/downloads). On 2026-12-04 nfs-media failed at boot and qBittorrent silently wrote ~12 GB to the 16 GB local disk under the mountpoint (user chose to delete it). Fixed 2026-12-05: /usr/local/bin/wait-for-nfs.sh checks+mounts both shares, override.conf RequiresMountsFor both, fstab mount-timeout=300 (backups *.bak-20261205). To see files hidden under a mountpoint: `mount --bind / /run/rootview`.

**Why:** the NAS VM boots alongside CT 107 and is slow to export NFS.
**How to apply:** if "Jellyfin not working", check `systemctl status docker` and the mounts in CT 107 first. Related: [[proxmox-cluster-access]].
