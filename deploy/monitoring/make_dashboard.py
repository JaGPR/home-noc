"""Writes home-noc-dashboard.json, the Grafana dashboard for the NOC's /metrics (app/metrics.py).

Kept as code so the panels stay consistent: python3 deploy/monitoring/make_dashboard.py
"""
import json
from pathlib import Path

DS = {"type": "prometheus", "uid": "noc-prom"}
ISP = 'isp=~"$isp"'
panels, pid = [], 0


def panel(kind, title, targets, x, y, w, h, unit=None, **extra):
    global pid
    pid += 1
    p = {"id": pid, "type": kind, "title": title, "datasource": DS, "gridPos": {"x": x, "y": y, "w": w, "h": h},
         "targets": [{"datasource": DS, "refId": chr(65 + i), **t} for i, t in enumerate(targets)],
         "fieldConfig": {"defaults": {"unit": unit} if unit else {}, "overrides": []}, "options": {}}
    for k, v in extra.items():
        if k == "defaults":
            p["fieldConfig"]["defaults"].update(v)
        else:
            p[k] = v
    panels.append(p)


def row(title, y):
    global pid
    pid += 1
    panels.append({"id": pid, "type": "row", "title": title, "collapsed": False, "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "panels": []})


def ts(expr, legend, **kw):
    return {"expr": expr, "legendFormat": legend, **kw}


STACK = {"custom": {"stacking": {"mode": "normal", "group": "A"}, "fillOpacity": 25, "lineWidth": 1}}
BARS = {"custom": {"drawStyle": "bars", "fillOpacity": 80, "stacking": {"mode": "normal", "group": "A"}}}

row("Right now", 0)
panel("stat", "Download now", [ts(f'sum(noc_wan_rate_bits{{direction="down",{ISP}}})', "")], 0, 1, 4, 4, "bps")
panel("stat", "Upload now", [ts(f'sum(noc_wan_rate_bits{{direction="up",{ISP}}})', "")], 4, 1, 4, 4, "bps")
panel("stat", "Data used this month", [ts(f"sum(noc_wan_month_bytes{{{ISP}}})", "")], 8, 1, 4, 4, "decbytes")
panel("stat", "WANs up", [ts(f"sum(noc_wan_up{{{ISP}}})", "up"), ts(f"count(noc_wan_up{{{ISP}}})", "of")], 12, 1, 4, 4, None,
      options={"textMode": "value_and_name", "colorMode": "none"})
panel("state-timeline", "WAN up / down", [ts(f"noc_wan_up{{{ISP}}}", "{{wan}}")], 16, 1, 8, 8, None,
      defaults={"mappings": [{"type": "value", "options": {"0": {"text": "down", "color": "red"}, "1": {"text": "up", "color": "green"}}}],
                "color": {"mode": "thresholds"}, "thresholds": {"mode": "absolute", "steps": [{"color": "red", "value": None}, {"color": "green", "value": 1}]}})
panel("timeseries", "Download per WAN", [ts(f'noc_wan_rate_bits{{direction="down",{ISP}}}', "{{wan}}")], 0, 5, 8, 8, "bps", defaults=STACK)
panel("timeseries", "Upload per WAN", [ts(f'noc_wan_rate_bits{{direction="up",{ISP}}}', "{{wan}}")], 8, 5, 8, 8, "bps", defaults=STACK)

row("Data used", 13)
panel("bargauge", "This month per ISP", [ts(f"sum by (isp) (noc_wan_month_bytes{{{ISP}}})", "{{isp}}", instant=True)], 0, 14, 8, 8, "decbytes",
      options={"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True})
panel("bargauge", "This month per WAN", [ts(f"sum by (wan) (noc_wan_month_bytes{{{ISP}}})", "{{wan}}", instant=True)], 8, 14, 8, 8, "decbytes",
      options={"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True})
panel("bargauge", "Top devices this month", [ts("topk(15, sum by (name) (noc_device_month_bytes))", "{{name}}", instant=True)], 16, 14, 8, 8,
      "decbytes", options={"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True})
panel("timeseries", "Data per day per ISP", [ts(f"sum by (isp) (increase(noc_wan_bytes_total{{{ISP}}}[1d]))", "{{isp}}", interval="1d")],
      0, 22, 12, 8, "decbytes", defaults=BARS)
panel("timeseries", "Data per hour per WAN", [ts(f"sum by (wan) (increase(noc_wan_bytes_total{{{ISP}}}[1h]))", "{{wan}}", interval="1h")],
      12, 22, 12, 8, "decbytes", defaults=BARS)

row("Link quality", 30)
panel("timeseries", "Latency per WAN (mwan3 check)", [ts("noc_wan_latency_ms", "{{wan}}")], 0, 31, 8, 8, "ms")
panel("timeseries", "Packet loss per WAN", [ts("noc_wan_loss_percent", "{{wan}}")], 8, 31, 8, 8, "percent")
panel("timeseries", "Hourly speed test", [ts(f"noc_wan_speedtest_mbps{{{ISP}}}", "{{wan}}")], 16, 31, 8, 8, "Mbits",
      defaults={"custom": {"drawStyle": "points", "pointSize": 6}})
panel("timeseries", "Fibre received power", [ts("noc_ont_rx_dbm", "{{ont}}")], 0, 39, 12, 7, "dBm")
panel("timeseries", "Fibre module temperature", [ts("noc_ont_temp_celsius", "{{ont}}")], 12, 39, 12, 7, "celsius")

# electricity meters (app/meter.py): the meter reports every 15-30 min, so lines are steps, not curves
STEP = {"custom": {"lineInterpolation": "stepAfter", "spanNulls": True}}
row("Electricity", 46)
panel("stat", "Today so far", [ts("noc_meter_today_kwh", "{{name}}")], 0, 47, 6, 4, "kwatth",
      options={"textMode": "value_and_name", "colorMode": "none"})
panel("stat", "Voltage now", [ts("noc_meter_voltage_volts", "{{name}}")], 6, 47, 6, 4, "volt",
      options={"textMode": "value_and_name", "colorMode": "background"},
      defaults={"color": {"mode": "thresholds"}, "thresholds": {"mode": "absolute", "steps": [
          {"color": "red", "value": None}, {"color": "orange", "value": 200}, {"color": "green", "value": 210},
          {"color": "orange", "value": 245}, {"color": "red", "value": 250}]}})
panel("stat", "Load now (V × A)", [ts("noc_meter_apparent_power_va", "{{name}}")], 12, 47, 6, 4, "voltamp",
      options={"textMode": "value_and_name", "colorMode": "none"})
panel("stat", "Minutes since the meter reported", [ts("(time() - noc_meter_reading_timestamp_seconds) / 60", "{{name}}")], 18, 47, 6, 4, "m",
      options={"textMode": "value_and_name", "colorMode": "none"})
panel("timeseries", "kWh per day", [ts("increase(noc_meter_kwh_total[1d])", "{{name}}", interval="1d")], 0, 51, 12, 8, "kwatth",
      defaults=BARS)
panel("timeseries", "kWh per hour", [ts("increase(noc_meter_kwh_total[1h])", "{{name}}", interval="1h")], 12, 51, 12, 8, "kwatth",
      defaults=BARS)
panel("timeseries", "Voltage", [ts("noc_meter_voltage_volts", "{{name}}")], 0, 59, 8, 8, "volt", defaults=STEP)
panel("timeseries", "Current", [ts("noc_meter_current_amps", "{{name}}")], 8, 59, 8, 8, "amp", defaults=STEP)
panel("timeseries", "Load (V × A)", [ts("noc_meter_apparent_power_va", "{{name}}")], 16, 59, 8, 8, "voltamp", defaults=STEP)
# the portal's 15-minute load profile, sanctioned load and predicted bill
panel("timeseries", "Demand every 15 min vs sanctioned load", [ts("noc_meter_demand_kw", "{{name}}"),
      ts("noc_meter_sanctioned_kw", "{{name}} sanctioned")], 0, 67, 12, 8, "kwatt", defaults=STEP,
      fieldConfig={"defaults": {"unit": "kwatt", **STEP}, "overrides": [{"matcher": {"id": "byRegexp", "options": ".*sanctioned"},
                   "properties": [{"id": "custom.lineStyle", "value": {"fill": "dash", "dash": [8, 6]}}]}]})
panel("timeseries", "Power factor", [ts("noc_meter_power_factor", "{{name}}")], 12, 67, 12, 8, "none",
      defaults={**STEP, "min": 0, "max": 1, "color": {"mode": "palette-classic"}})
panel("stat", "Predicted bill this month", [ts("noc_meter_predicted_bill_inr", "{{name}}")], 0, 75, 8, 4, "currencyINR",
      options={"textMode": "value_and_name", "colorMode": "none"})
panel("stat", "Peak demand today", [ts("noc_meter_peak_today_kw", "{{name}}")], 8, 75, 8, 4, "kwatt",
      options={"textMode": "value_and_name", "colorMode": "none"})
panel("stat", "Peak demand this month", [ts("noc_meter_month_peak_kw", "{{name}}")], 16, 75, 8, 4, "kwatt",
      options={"textMode": "value_and_name", "colorMode": "none"})

dashboard = {
    "uid": "home-noc", "title": "Home NOC", "tags": ["home-noc"], "timezone": "browser", "schemaVersion": 39, "version": 1,
    "refresh": "30s", "time": {"from": "now-24h", "to": "now"}, "editable": True, "graphTooltip": 1,
    "templating": {"list": [{"name": "isp", "label": "ISP", "type": "query", "datasource": DS, "query": "label_values(noc_wan_up, isp)",
                             "refresh": 2, "multi": True, "includeAll": True, "current": {"text": "All", "value": "$__all"},
                             "allValue": ".*"}]},
    "panels": panels,
}
out = Path(__file__).with_name("home-noc-dashboard.json")
out.write_text(json.dumps(dashboard, indent=1) + "\n", encoding="utf-8", newline="\n")
print(f"wrote {out} ({len(panels)} panels)")
