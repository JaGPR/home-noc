# Home NOC

A single-page command center for a home lab built on **OpenWrt**, **Pi-hole**,
**TP-Link Omada** and **Proxmox**: see every device, link and service in one place,
and make the common changes safely, with a preview, a confirmation, a read-back
check and an audit log for each one.

Plus the field notes that came with it: a **highly available Pi-hole** kit and a
**network audit playbook**.

---

## Features

| Tab | You see | You can do (always preview → confirm) |
|---|---|---|
| **Overview** | Every device up/down (ping or TCP), all WAN links with mwan3 latency/loss, which Pi-hole holds the DNS VIP (and the IPv6 VIP), fibre signal (Rx/Tx/temp/state) from your ONT, Proxmox and router health | — |
| **DNS** | Each Pi-hole: queries, % blocked, blocklist size, top blocked domains, top clients | Pause blocking (5/15/30/60 min or until resumed) and resume, on all Pi-holes at once |
| **Switch** | Every port: link, speed, PoE, profile, **native / untagged / tagged VLANs**; LAGs; networks with their DHCP source | Edit a port's VLANs or profile, enable/disable a port, edit a LAG's VLANs, create/edit/delete networks (VLANs); a new network can also tag a LAG and set up the router side (device, interface, DHCP) in one step, undone if any step fails |
| **Router** | Interfaces (IPv4 and IPv6 addresses and prefixes, gateway, zone, measured latency/loss), network devices, physical ports, ONT details and alarms, DHCP leases | Restart or diagnose a WAN; create / edit / delete devices and interfaces with a LuCI-style wizard (device → interface → firewall + DHCP → mwan3), applied with automatic rollback. See [docs/openwrt.md](docs/openwrt.md) |
| **MultiWAN** | mwan3 interfaces with live status, members, policies, rules in order | Edit tracking; create / edit / delete members, policies and rules; reorder rules |
| **Speed** | Live download and upload on every WAN (works with hardware flow offload, from the connection table), connections per WAN, total utilisation of the links' tested capacity, each WAN's latest speed test and history; **data used per WAN and per device** per month and per day, counted all the time (`/var/lib/noc/usage.json`), with monthly caps | Run a speed test on one WAN, on all one by one, or on all together for the total; pick a month of data used; set monthly caps and the daily Telegram summary |
| **Energy** | HPSEBL smart electricity meters (every connection on the account): total kWh, today so far, voltage, current, load, demand and power factor every 15 minutes against the sanctioned load, peak demand today and this month, HPSEBL's predicted bill, the meter's own time; kWh per day (NOC readings and portal) and per month; recent readings. See [docs/meter.md](docs/meter.md) | Set the HPSEBL login (write-only, tested in the preview), how often to read, alert limits and names; read now |
| **Alerts** | Telegram setup and pairing, open problems (with the diagnosed cause), recent alerts | Pair / unpair Telegram, send a test |
| **Settings** | Every setting the NOC uses; secrets shown only as set / not set | Edit DNS servers (Pi-holes, VIP, app passwords), add / edit / remove ISP boxes (modems, ONTs, fibre sticks), WAN groups and their diagnosis paths, fibre ONT sources, protected ports, router/AP/Omada/Proxmox connections, alert timing, site name. Changes apply live. Change the NOC password; a forgotten one is reset with a one-time code sent to Telegram (or `noc-passwd` on the console) |
| **Wi-Fi** | Every radio on the router and AP, every client with name, IP, signal and rates | — |
| **Proxmox** | Host CPU/RAM, storage fill, every VM/container (CPU, RAM, disk); in a cluster, every node (online/offline, CPU, RAM, storage, its guests) and quorum, with Telegram alerts when a node drops out or quorum is lost; with `hardware.host`, host CPU/GPU/board temperatures, fan speeds and RGB lighting | Set the case/CPU and GPU fans to Auto, Quiet, Balanced, Full or a fixed %; set the RAM, GPU and motherboard lighting mode and colour (guests stay read-only) |
| **Audit log** | Every change: when, from where, what, result | — |

**Telegram alerts and bot** (optional): devices, WAN links, Pi-holes, the DNS VIP and fibre optics are checked every 30 s, and a change that holds for two checks is sent to your paired chat. The bot answers `/status`, `/wan`, `/speed` (traffic now), `/usage` (data used this month), `/today`, `/dns`, `/optics` and more, and Telegram's `/` menu lists them all; and can restart a WAN or a whole ISP group or pause ad-blocking, each after a Confirm button. It also reports **Proxmox backups**: each finished run with every guest's result, plus failed, stuck or missed backups, a full or offline backup storage, and any guest of a backup job without a good backup in `telegram.backup_max_age_h` hours (default 36; in a cluster every node's backups count). `/backups` lists each guest's latest backup. See [docs/telegram.md](docs/telegram.md).

**Data used** (always on): `app/usage.py` reads the router's connection table every 30 s and keeps data used per WAN and per device, per day and month, in `/var/lib/noc/usage.json` (accurate with hardware flow offload, unlike nlbwmon). Optional Telegram alerts: a monthly cap per ISP group or WAN (`usage.caps_gb`, messages at 80% and 100%) and a daily summary (`usage.daily_summary`, `usage.summary_hour`), both set from the Speed tab.

**Electricity meters** (optional): `app/meter.py` reads HPSEBL smart meters through the API the HPSEBL app uses (`app/hpsebl.py`), keeps every new reading in `/var/lib/noc/meter.jsonl`, and alerts on low or high voltage, a meter that stops reporting, and failing reads. The bot's `/meter` gives the latest readings; `/metrics` and the Grafana dashboard's **Electricity** row graph them. See [docs/meter.md](docs/meter.md).

**Prometheus metrics** (optional): with `NOC_METRICS_TOKEN` in `secrets.env`, `GET /metrics` (header `Authorization: Bearer <token>`) serves per-WAN rate, data used, mwan3 latency and loss, speed tests, fibre levels and per-device data used for Prometheus and Grafana (`app/metrics.py`). `deploy/monitoring/setup.sh` sets both up in a fresh Debian 13 container or VM: `sh setup.sh http://<noc-address>:8080 < token-file` (the token on standard input, never on the command line). Prometheus scrapes every 30 s and keeps 2 years; Grafana (port 3000) gets the data source and the **Home NOC** dashboard (`deploy/monitoring/home-noc-dashboard.json`, generated by `make_dashboard.py`): rate and up/down per WAN, data used per ISP, WAN and device by month, day and hour, mwan3 latency and loss, speed tests and fibre levels. The admin password is written to `/root/grafana-admin-password`.

**PPPoE speed watch** (optional): an ISP can throttle one session of a multi-session PPPoE WAN while the rest stay fast. `app/speedwatch.py`, run hourly by cron (`deploy/noc-speedwatch.cron`), downloads a slice of `speedwatch.url` through every PPPoE interface on the router, retests a slow one, and sends Telegram a message when a session drops below `speedwatch.slow_mbps` and when it recovers. History: `/var/lib/noc/speedwatch.jsonl`.

**Proxmox host fans** (optional): the Proxmox tab shows the host's CPU, GPU and board temperatures and its fans, and sets the case/CPU fans and the amdgpu fan to Auto (firmware), a Quiet or Balanced curve, Full or a fixed %. Run `deploy/proxmox/install-noc-hw.sh "<the NOC's id_ed25519.pub>"` on the host and set `hardware.host`. The NOC's key there may run `noc-hw` and nothing else; the host's own `noc-hw` guard applies the mode, runs every fan at 100 % above 85 °C, and hands the fans back to the board and GPU if it stops. With OpenRGB on the host (`NOC_HW_OPENRGB=<the OpenRGB AppImage>` for the install script) the same card sets the RAM, GPU and motherboard lighting: each device's own modes and a colour, read back after the change and re-applied at boot by `noc-hw-lights.service`. More hosts go in `hardware.hosts` (`{"<node name>": "<address>"}`), each with its own card. An ASUS laptop (asus-wmi with custom fan curves) is detected by the install script: its CPU and GPU fans take the same modes, written to the firmware as an 8-point fan curve so the laptop keeps following it on its own, plus the ASUS profile (Quiet / Balanced / Performance).

**On phones**: below 900 px wide the sidebar becomes a slide-in menu and a bottom bar keeps Overview, Router, Switch and Alerts one tap away; on phones every table turns into one card per row, dialogs open as bottom sheets, and controls are touch-sized (fields use 16 px text so iOS doesn't zoom in). Add it to your home screen for a full-screen app.

### Safety model
- **Preview first.** Every change shows exactly what will happen, e.g.
  *"Tagged + IoT (VLAN 20) · Result → untagged: Default | tagged: …"*.
- **Protected items** (uplinks, servers) need their name typed to confirm. Some changes are **refused**:
  editing LAG member ports directly, changing a LAG's native VLAN (it carries the switch's management), editing the built-in management network.
- **Impact warnings.** Removing a VLAN from the uplink names the router interface it would cut;
  deleting a network is refused while any port still carries it.
- **Verified writes.** After a switch change the port is re-read and any mismatch is reported.
- **Least privilege.** Read-only Proxmox token, a dedicated SSH key, Pi-hole app passwords, an Omada API client. No personal passwords.

## Quick start
One command, as root on a Proxmox VE host:
```sh
bash -c "$(curl -fsSL https://raw.githubusercontent.com/JaGPR/home-noc/main/install.sh)"
```
It asks a few questions, then creates a Debian container, installs the NOC from a checksummed release, writes a first config and a read-only Proxmox token, and prints the URL and login. Optionally it sets up fan control on the host and collects the router's logs. It never touches an existing container, and everything else is in the NOC's Settings tab.

Add options after the word `install`, e.g. `bash -c "$(curl ...)" install --dry-run`:
`--dry-run` shows the plan and changes nothing; `--upgrade <CTID>` upgrades an installed NOC and keeps its config, secrets and logs; `--version vX.Y.Z` pins a release; `--config FILE` takes the answers from a file (`--yes` for defaults). See the top of [install.sh](install.sh).

Or by hand:
```sh
# 1. On the Proxmox host: create a Debian container
CTID=120 IP=192.0.2.20/24 GW=192.0.2.1 sh deploy/create-lxc.sh

# 2. Inside the container
git clone https://github.com/JaGPR/home-noc && cd home-noc
sh deploy/install.sh

# 3. Describe your network and add credentials
nano /etc/noc/config.json      # from config/config.example.json
nano /etc/noc/secrets.env      # from config/secrets.env.example
systemctl restart noc          # → http://<container-ip>:8080
```
Full guide: **[docs/deployment.md](docs/deployment.md)**

## Requirements
| Component | Tested with | Used for |
|---|---|---|
| Debian 12/13 (LXC or VM) | Debian 13 on Proxmox 9.2 | Runs the NOC (Python 3, FastAPI, Uvicorn from Debian packages) |
| OpenWrt | 25.12 | Router/AP data over SSH + ubus; mwan3 optional |
| Pi-hole | v6 | DNS stats and blocking control (app passwords) |
| TP-Link Omada controller | 6.2 with an SG2210P switch | Ports, LAGs, VLANs, networks (Open API, client mode) |
| Proxmox VE | 9.2 | Host and guest status (read-only token) |
| Optional | [luci-app-vsol-ddm](https://github.com/AliLostInTheDark/luci-app-vsol-ddm), [luci-app-hsgq-ddm](https://github.com/JaGPR/luci-app-hsgq-ddm) | Fibre ONT signal on the overview |

Any integration you leave out of `config.json` simply shows "not configured".

## Repository layout
```
app/                 NOC backend (app.py), watcher + Telegram bot (notify.py), backup watcher (backups.py), WAN diagnosis (diagnose.py),
                     Settings tab (settings.py), router/mwan3 editing (openwrt.py), UI (static/)
config/              config.example.json, secrets.env.example
deploy/              create-lxc.sh, install.sh, noc.service, proxmox-token.sh
pihole-ha/           keepalived health check + configs, nebula-sync service, gravity cron
tests/               smoke_test.py (backend), ui/ (browser tests, fixture sanitiser, sample data)
docs/
  deployment.md      install, configure, connect each system, Cloudflare Access
  pihole-ha.md       two-node Pi-hole with VIP failover and sync, IPv6 DNS VIP, plus pitfalls
  network-audit.md   read-only audit checklist with commands and red flags
  architecture.md    reference layout, NOC data flow, single points of failure
  telegram.md        alerts, bot commands, pairing, WAN groups
  openwrt.md         router and mwan3 editing, apply-with-rollback
  ipv6-multiwan.md   IPv6 load balancing over several WAN sessions with mwan3 and NAT66
  daily-publish-task.md  the scheduled task that publishes the live NOC here each morning
  meter.md           HPSEBL electricity meters: setup, what is read, alerts, metrics
```

## Tests
```sh
python tests/smoke_test.py                                  # backend, offline (needs the app's Python packages)
pip install ddt playwright && python -m playwright install chromium
python -m unittest discover -s tests/ui -p "test_*.py"     # UI: ~750 data-driven cases
```
The UI tests render the real page in Chromium against `tests/ui/fixtures.sample.json` (no NOC, network or
credentials needed) and check every tab at phone, tablet and desktop sizes: nothing scrolls sideways or spills out
of a card, touch targets and text fields are phone-sized, tables become cards, the drawer and bottom bar work,
dialogs fit the screen, plus unit tests of the page's JavaScript helpers. Without Playwright's Chromium they use an
installed Chrome or Edge. To refresh the fixtures from your own NOC, save its `/api/*` responses to
`tests/fixtures.json` (git-ignored) and run `python tests/ui/sanitize.py tests/fixtures.json tests/ui/fixtures.sample.json`:
it rewrites every address, MAC, ID and name into documentation values and refuses to write while anything real
survives. Put your own ISP and host names in `tests/ui/sanitize.local.json` (git-ignored; format in `sanitize.py`).

## API
All endpoints need a login session. `GET /api/meta`, `/api/overview`, `/api/router`,
`/api/ap`, `/api/dns`, `/api/switch`, `/api/proxmox`, `/api/audit`, `/api/alerts`, `/api/settings`, `/api/openwrt`, `/api/diagnose?target=`,
`/api/meter` (`POST /api/meter/read` reads the meters now).
Changes: `POST /api/actions/preview` → `{id, summary, detail, confirm_word}`, then
`POST /api/actions/confirm {id, confirm_text}`. Previews expire after 2 minutes.

## Security notes
- Keep the NOC on your LAN, or behind **Cloudflare Access / Tailscale**. It can change VLANs and pause DNS.
- `/etc/noc/secrets.env` and `config.json` are root-only (600). Never commit them; `.gitignore` excludes them.
- The UI has its own login on top of any tunnel authentication.

## License
MIT, see [LICENSE](LICENSE).
