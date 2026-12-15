---
name: hpsebl-meter-noc
description: "HPSEBL smart-meter reading built 2026-12-04 — reverse-engineered app API, standalone exporter, and the home-noc Energy integration (deployed to CT 106)"
metadata:
  node_type: memory
  type: project
  originSessionId: 459b45c6-50ac-45dc-8c00-e0aa749add25
  modified: 2026-12-04T18:44:15.028Z
---

HPSEBL (Himachal electricity) iOS app API, captured with mitmproxy 2026-12-04: ios.hpseb.in/ios/ vc.php (appVersion 1.0.12) -> login.php (form email=<10-digit mobile>, password) -> coninfo.php (3 connections on the account) -> smart-meter-entry.php (loginID=conid, userMob) -> jwt-token.php (conid) -> Apraava portal https://apraavahps-consumerportal.hpseb.co.in:8443 getDashboardOnToken -> Bearer (~10 min) -> API/getDigitalSinglePhaseMeterData + API/getLastSevenDaysConsumption. Bills: billdttest.php / billlink.php -> PDF on www.hpseb.in (fetched without a cookie).

- Standalone script: C:\Users\prabh\code\hpsebl-exporter\hpsebl_meter.py (+ capture/ with the mitm flows, which contain the user's password — private).
- home-noc integration (uncommitted in C:\Users\prabh\code\home-noc, deployed live 2026-12-04 22:39, backup /opt/noc.bak-20261204-223926): app/hpsebl.py, app/meter.py, Energy tab, settings_meter action (HPSEBL_MOBILE/HPSEBL_PASSWORD write-only, login tested in preview), /api/meter, /api/meter/read, /meter bot command, noc_meter_* metrics, Grafana "Electricity" row, docs/meter.md, tests/test_meter.py (98 ddt cases).
- 2026-12-04 22:50: user entered the login; verified live: all 3 connections have single-phase smart meters (…4911 "Home Uper" Kimbal, …5615 "Piche wala", …5733 "Age wala"). Gotchas found live: the portal API is on port **5443** (the page/durl is 8443, which 404s); live "kwh"/"kwh_exp" are **Wh** ("maxkwh" = same register in kWh, "maxkvah" = kVAh register); the portal week row's "reading" is the meter at the START of that day.
- 2026-12-04 23:15 extras live (backup /opt/noc.bak-20261204-231000): getLoadProfile {"kno","date"} (15-min blocks: kWh, kW, PF; newest first), getDayWiseUsageAnalysis (keys "today"/"previouse", columns incl. kw peak + sanctionLoad), getMonthWiseUsageAnalysis (currentYear/previousYear), getPredictiveBill {"kno","mtrno"} (not meterNo). Sanctioned loads: 4, 4, 2 kW. Portal keeps ONE token per connection (phone app use evicts the NOC's; client retries once). A full read of 3 meters takes ~150 s. demand_pct alert (default 90 %), volt_high set to 253 by the user. Probed but "NO DATA": getVoltageRegulation, getPowerOffEvents, getContractVsMaxDemand, getPreviouDayConsumption, getDailyTOD; getOnDemandData not tried (may command the meter — ask first).
- 2026-12-05: live power-cut alert = NOC device check "Mains power (WiZ plug)" (iot, follows MAC 98:77:d5:09:80:56, WiZ ESP25_SOCKET_01 at 10.10.10.125, local UDP API on 38899 incl. getPower) in a non-inverter socket; tested end to end (down alert ~30-40 s, recovery alert). It's the user's only smart plug, so server power isn't measured yet. Haier fridge 10.10.10.206: U+ uSDK e_4.5.20, TCP 56800 local protocol but status frames encrypted per session — user chose plug + ESP32/DS18B20 sensors instead (not bought yet).
- Still open: Grafana at 10.10.10.60 needs the new dashboard JSON copied to /var/lib/grafana/dashboards/ (its SSH host key is not in known_hosts; ask before trusting it). Repo changes uncommitted. Supply voltage there runs 249–261 V, above the default volt_high 250.

Related: [[network-dashboard-plan]], [[dev-rules-testing]].
