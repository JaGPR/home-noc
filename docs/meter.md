# Electricity meters (HPSEBL smart meters)

The NOC reads HPSEBL smart meters the way the HPSEBL iOS app does, for every connection on your HPSEBL account,
keeps the readings, graphs them and sends alerts.

## Setup

1. Open the **Energy** page and press **Set up…**.
2. Enter the mobile number and password you sign in to the HPSEBL app with. The preview logs in once and lists
   the connections it found; nothing is saved until you confirm.
3. Confirm. The first readings arrive within a minute.

The mobile number and password are kept in `/etc/noc/secrets.env` (`HPSEBL_MOBILE`, `HPSEBL_PASSWORD`, mode 600).
The page never shows them; an empty box keeps the current value.

## What is read

| From | What | How often |
|---|---|---|
| `ios.hpseb.in` | Login, the account's connections, a short-lived token per connection | Once, then again when a token is about to expire (about every 10 minutes while reading) |
| Apraava meter portal | Latest reading: total kWh (import and export), voltage, current, maximum demand, the meter's own time | Every `interval_s` (default 10 minutes) |
| Apraava meter portal | Today's **load profile**: kWh, demand (kW) and power factor of every 15-minute block | With every reading (yesterday's once a day) |
| Apraava meter portal | kWh per day for the last 7 days; daily figures for about two months (kWh, kVAh, each day's peak demand, the **sanctioned load**); monthly figures for up to two years; this month's **predicted bill** | Every 6 hours |

The portal API keeps **one token per connection**: opening the meter screen in the HPSEBL app takes the NOC's
token away, and the NOC simply gets a new one at its next read.

The meters report on their own schedule (often every 15–30 minutes), so a reading can be some minutes old and
reading more often only finds a new value sooner. **Load** is voltage × current (VA), an estimate of what the
house draws at the meter's last reading.

A connection without a smart meter is shown as such and asked again every 6 hours.

## Stored

- `/var/lib/noc/meter.jsonl`: one line per new reading (`conid`, meter time `ts`, `kwh`, `kwh_export`, `v`, `a`,
  `va`, `md_kw`), kept for good. About 35 KB a day for three meters.
- `/var/lib/noc/meter.json`: each meter's latest reading, details, the portal's last 7 days, alert state.

**kWh per day** on the page comes from these readings: a day's last reading minus the previous day's last.

## Alerts (Telegram)

| Alert | When | Setting |
|---|---|---|
| Voltage low / high | Below `volt_low` or above `volt_high` for `confirm_readings` new readings in a row; and when it is back to normal | 200 V / 250 V, 2 readings |
| Meter not reporting | Its last reading is older than `stale_h` hours; and when it reports again | 3 hours |
| Reading failing | Reads fail for `fail_alert_min` minutes (a changed password, the portal down); and when they work again | 60 minutes |
| High demand | A 15-minute block's demand reaches `demand_pct` % of the sanctioned load; once a day per meter (0 = off) | 90 % |

All are set on the Energy page (**Settings…**). `/meter` in the bot shows each meter's latest reading, today's use
and the last days.

## Config

`config.json` → `"meter"`:

```json
{"enabled": true, "interval_s": 600, "connections": [], "names": {"<connection id>": "Home"},
 "volt_low": 200, "volt_high": 250, "confirm_readings": 2, "stale_h": 3, "fail_alert_min": 60, "alerts": true,
 "demand_pct": 90}
```

`connections` empty means every connection on the account.

## Metrics

With `NOC_METRICS_TOKEN` set, `/metrics` adds, labelled `conid`, `name` and `meter`:
`noc_meter_kwh_total`, `noc_meter_export_kwh_total`, `noc_meter_voltage_volts`, `noc_meter_current_amps`,
`noc_meter_apparent_power_va`, `noc_meter_max_demand_kw`, `noc_meter_reading_timestamp_seconds`,
`noc_meter_today_kwh`, `noc_meter_read_ok`, `noc_meter_demand_kw` and `noc_meter_power_factor` (the latest 15-minute
block), `noc_meter_peak_today_kw`, `noc_meter_month_peak_kw`, `noc_meter_sanctioned_kw`, `noc_meter_predicted_bill_inr`,
`noc_meter_predicted_month_kwh`. The Grafana dashboard's **Electricity** row shows today's use, voltage and load now,
minutes since each meter reported, kWh per day and per hour, voltage, current and load over time, 15-minute demand
against the sanctioned load, power factor, peak demand today and this month, and the predicted bill.

## Limits

- Only single-phase meters are read (`getDigitalSinglePhaseMeterData`, the call the app makes). A three-phase meter
  shows its details but its readings may fail.
- The API is HPSEBL's private app API. If HPSEBL changes it or retires app version 1.0.12, reads fail and the
  "Reading failing" alert says so.
