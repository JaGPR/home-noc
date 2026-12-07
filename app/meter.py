"""Electricity meters (HPSEBL smart meters): read all the time, kept, graphed and alerted on.

Every `interval_s` the collector reads each connection's meter through app/hpsebl.py. A reading whose meter time
is new is appended to VAR/meter.jsonl (one line per reading, kept for good: about 35 KB a day for 3 meters), so the
NOC has the history the portal itself doesn't keep. The portal's own last-7-days figures are fetched every
WEEK_EVERY_S. Connections without a smart meter are asked again only every NO_METER_RETRY_S.

The meter reports on its own schedule (often every 15-30 minutes), so a reading can be some minutes old; "stale"
means it stopped reporting altogether.

With every read it also fetches today's 15-minute load profile (kWh, demand in kW and power factor per block), and
once a day yesterday's; every WEEK_EVERY_S the portal's daily and monthly figures (with each day's and month's peak
demand and the sanctioned load) and this month's predicted bill. These extras never fail the reading itself.

Alerts on Telegram (config "meter"): voltage below volt_low or above volt_high for confirm_readings new readings
in a row (and back to normal), a meter that hasn't reported for stale_h hours, the meter readings failing for
fail_alert_min minutes (e.g. a changed password), and a 15-minute demand at demand_pct % of the sanctioned load or
more (once a day per meter; 0 = off).

Config: C["meter"] = {"enabled", "interval_s", "connections": [ids, empty = every one on the account],
"names": {id: label}, "volt_low", "volt_high", "confirm_readings", "stale_h", "fail_alert_min", "alerts"}.
Secrets: HPSEBL_MOBILE, HPSEBL_PASSWORD in secrets.env.
State in VAR/meter.json: {"meters": {id: {"label", "info", "last", "week", "week_at", "error", "no_meter_at"}},
"alerts": {id: {...}}}.
"""
import html
import json
import threading
import time

import hpsebl

DEFAULTS = {"enabled": False, "interval_s": 600, "connections": [], "names": {}, "volt_low": 200,
            "volt_high": 250, "confirm_readings": 2, "stale_h": 3, "fail_alert_min": 60, "alerts": True,
            "demand_pct": 90}
WEEK_EVERY_S = 6 * 3600      # the portal's last 7 days, its daily and monthly figures and the predicted bill
NO_METER_RETRY_S = 6 * 3600
LIST_EVERY_S = 6 * 3600       # how often the account's connection list is read again
HISTORY_DAYS = 35             # what the collector keeps in memory for the page and daily totals
HISTORY_LINES = 20000
e = html.escape


def settings(cfg):
    out = {**DEFAULTS, **(cfg or {})}
    out["names"] = dict(out.get("names") or {})
    out["connections"] = [str(c) for c in out.get("connections") or []]
    return out


def short(cid):
    """A connection id shown briefly: its last 4 digits."""
    return "…" + str(cid)[-4:]


def label_of(cid, meters, cfg):
    name = (cfg.get("names") or {}).get(cid) or (meters.get(cid) or {}).get("label") or ""
    return f"{name} ({short(cid)})" if name else short(cid)


# ---------------------------------------------------------------- history
def history_line(cid, r):
    return {"conid": cid, "ts": r["ts"], "fetched": round(r["fetched"]), "kwh": r["kwh"], "kwh_export": r["kwh_export"],
            "v": r["v"], "a": r["a"], "va": r["va"], "md_kw": r["md_kw"]}


def day_of(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def daily(rows, cid, days=31, now=None):
    """kWh used per day from a meter's readings, oldest first: the day's last reading minus the previous day's last
    (or the day's first, for the first day). The last entry is today so far. [{"day", "kwh", "complete"}]."""
    last_of = {}
    first_of = {}
    for r in rows:
        if r.get("conid") != cid or not isinstance(r.get("kwh"), (int, float)) or not r.get("ts"):
            continue
        d = day_of(r["ts"])
        if d not in first_of or r["ts"] < first_of[d][0]:
            first_of[d] = (r["ts"], r["kwh"])
        if d not in last_of or r["ts"] >= last_of[d][0]:
            last_of[d] = (r["ts"], r["kwh"])
    out, prev = [], None
    today = day_of(now or time.time())
    for d in sorted(last_of):
        base = prev if prev is not None else first_of[d][1]
        used = last_of[d][1] - base
        out.append({"day": d, "kwh": round(used, 3) if used >= 0 else None, "complete": d < today})
        prev = last_of[d][1]
    return out[-days:]


def today_kwh(rows, cid, now=None, week=None):
    """kWh used today so far. From the NOC's own readings when it has one from before today; otherwise from the
    portal's yesterday: its "reading" is the meter at the start of that day and "kwh" that day's use, so today
    began at reading + kwh (checked against live readings: the end-of-day reading would give twice the usual use)."""
    now = now or time.time()
    today = day_of(now)
    mine = [r for r in rows if r.get("conid") == cid and isinstance(r.get("kwh"), (int, float)) and r.get("ts")]
    d = daily(rows, cid, 2, now)
    if any(day_of(r["ts"]) < today for r in mine):
        return d[-1]["kwh"] if d and d[-1]["day"] == today else None
    latest = max((r for r in mine if day_of(r["ts"]) == today), key=lambda r: r["ts"], default=None)
    yday = day_of(now - 86400)
    w = next((x for x in week or [] if x.get("day") == yday), None)
    if latest and w and isinstance(w.get("reading"), (int, float)) and isinstance(w.get("kwh"), (int, float)):
        used = latest["kwh"] - (w["reading"] + w["kwh"])
        if used >= 0:
            return round(used, 3)
    return d[-1]["kwh"] if d and d[-1]["day"] == today else None


# ---------------------------------------------------------------- alerts
def volt_state(v, cfg):
    if not isinstance(v, (int, float)):
        return None
    if v < cfg["volt_low"]:
        return "low"
    if v > cfg["volt_high"]:
        return "high"
    return "ok"


def alert_state(alerts, cid):
    a = alerts.setdefault(cid, {})
    for k, v in (("volt", "ok"), ("cand", None), ("streak", 0), ("stale", False), ("fail_since", None),
                 ("fail_sent", False), ("demand_day", None)):
        a.setdefault(k, v)
    return a


def sanction_kw(m):
    """The connection's sanctioned load (kW): the newest the portal's daily or monthly figures give."""
    for key in ("days", "months"):
        for r in reversed(m.get(key) or []):
            if isinstance(r.get("sanction_kw"), (int, float)) and r["sanction_kw"] > 0:
                return r["sanction_kw"]
    return None


def peak_block(blocks):
    vals = [b for b in blocks or [] if isinstance(b.get("kw"), (int, float))]
    return max(vals, key=lambda b: b["kw"]) if vals else None


def check_demand(alerts, cid, label, m, cfg, site, now):
    """Once a day per meter: today's highest 15-minute demand reached demand_pct % of the sanctioned load."""
    pct, limit = cfg.get("demand_pct") or 0, sanction_kw(m)
    today = day_of(now)
    if not pct or not limit or m.get("profile_day") != today:
        return []
    peak = peak_block(m.get("profile"))
    a = alert_state(alerts, cid)
    if not peak or peak["kw"] < limit * pct / 100 or a["demand_day"] == today:
        return []
    a["demand_day"] = today
    return [f"{'🔴' if peak['kw'] >= limit else '🟠'} <b>{e(site)}</b> · ⚡ {e(label)}\nDemand {peak['kw']:.2f} kW in the "
            f"15 minutes to {e(peak['time'])}: {100 * peak['kw'] / limit:.0f}% of the sanctioned {limit:g} kW."]


def check(alerts, cid, label, result, cfg, site, now, new_reading):
    """One meter's alert state after a read. `result` is the reading or an exception. Returns the messages due.
    alerts[cid] = {"volt": confirmed state, "cand": candidate, "streak", "stale": bool, "fail_since", "fail_sent",
    "demand_day"}."""
    a = alert_state(alerts, cid)
    msgs = []
    head = f"<b>{e(site)}</b> · ⚡ {e(label)}"
    if isinstance(result, Exception):
        if a["fail_since"] is None:
            a["fail_since"] = now
        if not a["fail_sent"] and now - a["fail_since"] >= cfg["fail_alert_min"] * 60:
            a["fail_sent"] = True
            msgs.append(f"🔴 {head}\nMeter readings are failing for {int((now - a['fail_since']) // 60)} min: {e(str(result))}")
        return msgs
    if a["fail_sent"]:
        msgs.append(f"🟢 {head}\nMeter readings work again.")
    a["fail_since"], a["fail_sent"] = None, False
    r = result
    age = now - r["ts"] if r.get("ts") else None
    if age is not None and age > cfg["stale_h"] * 3600:
        if not a["stale"]:
            a["stale"] = True
            msgs.append(f"🟠 {head}\nThe meter hasn't reported for {age / 3600:.1f} h (last reading "
                        f"{time.strftime('%d %b %H:%M', time.localtime(r['ts']))}).")
    elif a["stale"] and age is not None:
        a["stale"] = False
        msgs.append(f"🟢 {head}\nThe meter is reporting again.")
    if not new_reading:
        return msgs
    s = volt_state(r.get("v"), cfg)
    if s is None:
        return msgs
    if s == a["volt"]:
        a["cand"], a["streak"] = None, 0
        return msgs
    a["streak"] = a["streak"] + 1 if a["cand"] == s else 1
    a["cand"] = s
    if a["streak"] >= cfg["confirm_readings"]:
        old, a["volt"], a["cand"], a["streak"] = a["volt"], s, None, 0
        if s == "ok":
            msgs.append(f"🟢 {head}\nVoltage back to normal: {r['v']:.0f} V (was {old}).")
        else:
            limit = cfg["volt_low"] if s == "low" else cfg["volt_high"]
            msgs.append(f"{'🟠' if s == 'low' else '🔴'} {head}\nVoltage {s}: {r['v']:.0f} V "
                        f"({'below' if s == 'low' else 'above'} {limit} V for {cfg['confirm_readings']} readings).")
    return msgs


# ---------------------------------------------------------------- views
def view(state, rows, cfg, now=None, error=None, enabled=True, configured=True):
    """The /api/meter answer."""
    now = now or time.time()
    meters = state.get("meters") or {}
    out = []
    for cid in sorted(meters):
        m = meters[cid]
        last = m.get("last")
        recent = [r for r in rows if r.get("conid") == cid][-48:]
        profile = m.get("profile") if m.get("profile_day") == day_of(now) else []
        latest = (profile or m.get("profile_prev") or [None])[-1]
        peak = peak_block(profile)
        month = day_of(now)[:7]
        this_month = next((r for r in m.get("months") or [] if r.get("month") == month), None)
        out.append({"id": cid, "short": short(cid), "label": label_of(cid, meters, cfg), "name": (cfg.get("names") or {}).get(cid) or m.get("label") or "",
                    "no_meter": bool(m.get("no_meter_at")), "error": m.get("error"), "info": m.get("info") or {},
                    "last": last, "age_s": round(now - last["ts"]) if last and last.get("ts") else None,
                    "volt": volt_state((last or {}).get("v"), cfg), "today_kwh": today_kwh(rows, cid, now, m.get("week")),
                    "daily": daily(rows, cid, 31, now), "week": m.get("week") or [],
                    "recent": list(reversed(recent)), "alerts": (state.get("alerts") or {}).get(cid) or {},
                    # the portal's extras (15-minute load profile, daily and monthly figures, predicted bill)
                    "profile": profile or [], "profile_prev": m.get("profile_prev") or [],
                    "profile_prev_day": m.get("profile_prev_day"), "block": latest,
                    "pf": (latest or {}).get("pf"), "demand_kw": (latest or {}).get("kw"),
                    "peak_today": peak, "sanction_kw": sanction_kw(m),
                    "portal_days": (m.get("days") or [])[-31:], "months": m.get("months") or [],
                    "month_peak_kw": (this_month or {}).get("kw"), "bill": m.get("bill"),
                    "extra_error": m.get("extra_error")})
    return {"enabled": enabled, "configured": configured, "error": error, "meters": out,
            "settings": {k: v for k, v in cfg.items()}, "checked_at": state.get("checked_at")}


def ago(seconds):
    s = int(max(0, seconds))
    if s < 90:
        return f"{s}s"
    if s < 5400:
        return f"{s // 60}m"
    return f"{s // 3600}h {s % 3600 // 60}m"


def text(v, site, now=None):
    """The bot's /meter."""
    now = now or time.time()
    if not v["enabled"]:
        return "Electricity meters are off. Turn them on from the NOC's Energy page."
    if not v["configured"]:
        return "The HPSEBL mobile number and password are not set. Add them on the NOC's Energy page."
    lines = [f"<b>{e(site)}</b> · ⚡ Electricity · {time.strftime('%H:%M', time.localtime(now))}"]
    if v.get("error"):
        lines.append(f"⚠️ {e(v['error'])}")
    shown = 0
    for m in v["meters"]:
        if m["no_meter"]:
            continue
        shown += 1
        r = m["last"]
        lines.append(f"\n<b>{e(m['label'])}</b>")
        if not r:
            lines.append(f"no reading yet{' · ' + e(m['error']) if m.get('error') else ''}")
            continue
        flag = {"low": " 🟠 low", "high": " 🔴 high"}.get(m["volt"], "")
        lines.append(f"{r['kwh']:.1f} kWh total" + (f" · today {m['today_kwh']:.2f} kWh" if m["today_kwh"] is not None else ""))
        lines.append(f"{r['v']:.0f} V{flag} · {r['a']:.2f} A · ~{r['va']:.0f} VA" if r.get("va") is not None else
                     f"{r.get('v')} V · {r.get('a')} A")
        if m.get("block"):
            b, lim = m["block"], m.get("sanction_kw")
            lines.append(f"last 15 min: {b['kw']:.2f} kW" + (f" · PF {b['pf']:.2f}" if b.get("pf") is not None else "")
                         + f" (to {e(b['time'])})" if b.get("kw") is not None else "")
            if m.get("peak_today"):
                p = m["peak_today"]
                lines.append(f"peak today {p['kw']:.2f} kW at {e(p['time'])}" + (f" of {lim:g} kW sanctioned" if lim else ""))
        if r.get("md_kw") is not None:
            lines.append(f"max demand {r['md_kw']:.2f} kW")
        if m.get("bill") and m["bill"].get("amount") is not None:
            lines.append(f"bill this month ~₹{m['bill']['amount']:.0f}"
                         + (f" (≈{m['bill']['kwh']:.0f} kWh)" if m["bill"].get("kwh") is not None else ""))
        if m["age_s"] is not None:
            lines.append(f"<i>meter time {time.strftime('%H:%M', time.localtime(r['ts']))} ({ago(m['age_s'])} ago)</i>")
        if m.get("error"):
            lines.append(f"⚠️ last read failed: {e(m['error'])}")
        done = [d for d in m["week"] if isinstance(d.get("kwh"), (int, float))][-3:]
        if done:
            lines.append("last days: " + ", ".join(f"{d['day'][5:]} {d['kwh']:.1f}" for d in done) + " kWh")
    if not shown:
        lines.append("No smart meter found yet on this account." if not v.get("error") else "")
    return "\n".join(l for l in lines if l is not None).strip()


def samples(v):
    """The meter lines of /metrics, as metrics.render() takes them."""
    out = []
    for m in v["meters"]:
        r = m["last"]
        if m["no_meter"] or not r:
            continue
        lab = {"conid": m["id"], "name": m["label"], "meter": r.get("meter") or (m["info"] or {}).get("mtrno")}
        out += [("noc_meter_kwh_total", lab, r.get("kwh")), ("noc_meter_export_kwh_total", lab, r.get("kwh_export")),
                ("noc_meter_voltage_volts", lab, r.get("v")), ("noc_meter_current_amps", lab, r.get("a")),
                ("noc_meter_apparent_power_va", lab, r.get("va")), ("noc_meter_max_demand_kw", lab, r.get("md_kw")),
                ("noc_meter_reading_timestamp_seconds", lab, r.get("ts")),
                ("noc_meter_today_kwh", lab, m.get("today_kwh")),
                ("noc_meter_read_ok", lab, 0 if m.get("error") else 1),
                ("noc_meter_demand_kw", lab, m.get("demand_kw")), ("noc_meter_power_factor", lab, m.get("pf")),
                ("noc_meter_peak_today_kw", lab, (m.get("peak_today") or {}).get("kw")),
                ("noc_meter_month_peak_kw", lab, m.get("month_peak_kw")),
                ("noc_meter_sanctioned_kw", lab, m.get("sanction_kw")),
                ("noc_meter_predicted_bill_inr", lab, (m.get("bill") or {}).get("amount")),
                ("noc_meter_predicted_month_kwh", lab, (m.get("bill") or {}).get("kwh"))]
    return out


# ---------------------------------------------------------------- the thread
def load(path):
    try:
        d = json.loads(path.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


class Collector:
    def __init__(self, noc, client_factory=None):
        self.noc, self.lock = noc, threading.Lock()
        self.path, self.hist_path = noc.VAR / "meter.json", noc.VAR / "meter.jsonl"
        self.state = load(self.path)
        self.state.setdefault("meters", {})
        self.state.setdefault("alerts", {})
        self.rows = self._load_rows()
        self.error = None
        self.client, self.client_key = None, None
        self.client_factory = client_factory or hpsebl.Client
        self.listed_at = 0
        self.wake = threading.Event()

    def _load_rows(self):
        cut = time.time() - HISTORY_DAYS * 86400
        out = []
        try:
            for line in self.noc.tail_jsonl(self.hist_path, HISTORY_LINES):
                if isinstance(line, dict) and (line.get("ts") or 0) >= cut:
                    out.append(line)
        except Exception:
            pass
        return sorted(out, key=lambda r: (r.get("ts") or 0))

    def cfg(self):
        return settings((getattr(self.noc, "C", {}) or {}).get("meter"))

    def creds(self):
        E = getattr(self.noc, "E", {}) or {}
        return E.get("HPSEBL_MOBILE", ""), E.get("HPSEBL_PASSWORD", "")

    def get_client(self):
        key = self.creds()
        if not all(key):
            raise hpsebl.AuthError("the HPSEBL mobile number and password are not set")
        if self.client is None or self.client_key != key:
            self.client, self.client_key, self.listed_at = self.client_factory(*key), key, 0
        return self.client

    def view(self, now=None):
        cfg = self.cfg()
        with self.lock:
            st, rows = json.loads(json.dumps(self.state)), list(self.rows)
        return view(st, rows, cfg, now, self.error, cfg["enabled"], all(self.creds()))

    def step(self, now=None):
        """Read every meter once. Returns the messages it queued.

        Works on a copy of the state and swaps each meter in under the lock when it is done, so the page (view())
        never sees a meter half-updated and never reads a dict while it changes."""
        cfg = self.cfg()
        now = now or time.time()
        client = self.get_client()
        with self.lock:
            meters = json.loads(json.dumps(self.state["meters"]))
            alerts = json.loads(json.dumps(self.state["alerts"]))

        def publish():
            with self.lock:
                self.state["meters"] = json.loads(json.dumps(meters))
                self.state["alerts"] = json.loads(json.dumps(alerts))
        if cfg["connections"]:
            for cid in cfg["connections"]:
                meters.setdefault(cid, {})
        if not cfg["connections"] and (now - self.listed_at > LIST_EVERY_S or not meters):
            for cid, label in client.connections():
                meters.setdefault(cid, {})["label"] = label
            self.listed_at = now
            publish()
        wanted = cfg["connections"] or list(meters)
        site = getattr(self.noc, "SITE_NAME", "NOC")
        msgs, new_rows = [], []
        for cid in wanted:
            m = meters.setdefault(cid, {})
            if m.get("no_meter_at") and now - m["no_meter_at"] < NO_METER_RETRY_S:
                continue
            label = label_of(cid, meters, cfg)
            try:
                r = client.live(cid)
                if not m.get("info"):
                    m["info"] = client.info(cid)
                if now - (m.get("week_at") or 0) > WEEK_EVERY_S:
                    m["week"], m["week_at"] = client.week(cid), now
                m.pop("no_meter_at", None)
                new = r.get("ts") is not None and r["ts"] != (m.get("last") or {}).get("ts")
                m["last"], m["error"] = r, None
                if new:
                    new_rows.append(history_line(cid, r))
                self.extras(client, cid, m, now)
                if cfg["alerts"]:
                    msgs += check(alerts, cid, label, r, cfg, site, now, new)
                    msgs += check_demand(alerts, cid, label, m, cfg, site, now)
            except hpsebl.NoMeter as ex:
                m["no_meter_at"], m["error"] = now, str(ex)
            except Exception as ex:   # the portal or the internet away: try again next time
                m["error"] = str(ex) or type(ex).__name__
                if cfg["alerts"]:
                    msgs += check(alerts, cid, label, ex, cfg, site, now, False)
            publish()
        with self.lock:
            self.state["checked_at"] = now
            if new_rows:
                with open(self.hist_path, "a") as f:
                    for row in new_rows:
                        f.write(json.dumps(row) + "\n")
                cut = now - HISTORY_DAYS * 86400
                self.rows = [r for r in self.rows + new_rows if (r.get("ts") or 0) >= cut]
            save(self.path, self.state)
        self._send(msgs)
        return msgs

    def loop(self):
        while True:
            cfg = self.cfg()
            started = time.time()
            if cfg["enabled"]:
                try:
                    self.step()
                    self.error = None
                    self.login_ok()
                except Exception as ex:
                    self.error = str(ex) or type(ex).__name__
                    self.login_failed(ex, started)
            self.wake.wait(max(30, cfg["interval_s"] - (time.time() - started)))
            self.wake.clear()

    def extras(self, client, cid, m, now):
        """The portal's extras for one meter. A failure is kept in m["extra_error"]; the reading still counts."""
        errs = []

        def get(what, fn):
            try:
                return fn()
            except hpsebl.NoMeter:
                raise
            except Exception as ex:
                errs.append(f"{what}: {ex or type(ex).__name__}")
                return None
        today, yday = day_of(now), day_of(now - 86400)
        prof = get("load profile", lambda: client.load_profile(cid, today))
        if prof is not None:
            m["profile"], m["profile_day"] = prof, today
        if m.get("profile_prev_day") != yday:
            prev = get("yesterday's load profile", lambda: client.load_profile(cid, yday))
            if prev:
                m["profile_prev"], m["profile_prev_day"] = prev, yday
        if now - (m.get("extras_at") or 0) > WEEK_EVERY_S:
            got = 0
            for key, what, fn in (("days", "daily figures", client.days), ("months", "monthly figures", client.months),
                                  ("bill", "predicted bill", client.bill)):
                v = get(what, lambda fn=fn: fn(cid))
                if v is not None:
                    m[key], got = v, got + 1
            if got:
                m["extras_at"] = now
        m["extra_error"] = "; ".join(errs) or None

    def login_failed(self, ex, now):
        """The whole read failed (login refused, HPSEBL away): one alert after fail_alert_min, like a meter's."""
        cfg = self.cfg()
        if not cfg["alerts"]:
            return
        with self.lock:
            msgs = check(self.state["alerts"], "_login", "HPSEBL login", ex, cfg,
                         getattr(self.noc, "SITE_NAME", "NOC"), now, False)
        self._send(msgs)

    def login_ok(self):
        with self.lock:
            a = self.state["alerts"].pop("_login", None)
        if a and a.get("fail_sent") and self.cfg()["alerts"]:
            self._send([f"🟢 <b>{e(getattr(self.noc, 'SITE_NAME', 'NOC'))}</b> · ⚡ HPSEBL login\nMeter readings work again."])

    def _send(self, msgs):
        tg = getattr(self.noc, "TG", None)
        for msg in msgs:
            if tg is not None:
                tg.queue(msg)

    def poke(self):
        """Read now (after a settings change, or the page's Read now button)."""
        self.wake.set()

    def start(self):
        threading.Thread(target=self.loop, name="noc-meter", daemon=True).start()
