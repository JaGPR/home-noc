"""Electricity meters: app/hpsebl.py (the HPSEBL client), app/meter.py (collector, history, alerts, views) and their
wiring (/api/meter, settings_meter, /metrics, the bot's /meter).

Offline: HPSEBL is a fake session answering like the real servers (recorded shapes, documentation numbers), and the
app runs on the example config with dummy secrets, like test_metrics.py.  Run:  python -m unittest tests/test_meter.py
"""
import base64
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit

import requests
from ddt import data, ddt, unpack

ROOT = Path(__file__).resolve().parents[1]
ETC = Path(tempfile.mkdtemp())
VAR = Path(tempfile.mkdtemp())
EXAMPLE = json.loads((ROOT / "config" / "config.example.json").read_text())
SECRETS = ("PIHOLE_A_PASS=x\nPIHOLE_B_PASS=x\nOMADA_CLIENT_ID=x\nOMADA_CLIENT_SECRET=x\nPVE_TOKEN=x\n"
           "NOC_ADMIN_USER=admin\nNOC_ADMIN_PASS=test-pass\nNOC_SESSION_KEY=" + "ab" * 32 + "\nNOC_METRICS_TOKEN=m3tr1cs\n")
(ETC / "config.json").write_text(json.dumps(EXAMPLE))
(ETC / "secrets.env").write_text(SECRETS)
os.environ["NOC_ETC"], os.environ["NOC_VAR"] = str(ETC), str(VAR)
os.environ["NOC_NO_WORKERS"] = "1"
sys.path.insert(0, str(ROOT / "app"))

from fastapi.testclient import TestClient  # noqa: E402
import app as noc  # noqa: E402
import hpsebl as H  # noqa: E402
import meter as M  # noqa: E402

A, B, C3 = "100000000001", "100000000002", "100000000003"
MOBILE, PASSWORD = "9000000001", "pw-test"
PORTAL = "https://portal.example.test:8443"      # the portal page (jwt-token.php's durl)
PORTAL_API = "https://portal.example.test:5443"  # its API: the page's own port answers 404, like the real one


def jwt(exp_ms):
    def b64(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{b64({'alg': 'HS256'})}.{b64({'sub': '1', 'exp': exp_ms})}.sig"


def meter_clock(minutes=0):
    """The meter's clock `minutes` from now, as the portal writes it. Readings stay fresh, so tests that run any
    day get no "meter hasn't reported" alerts (a fixed 2026-12-04 time made them fail from that night on)."""
    t = (int(time.time()) // 60 + minutes) * 60
    return time.strftime("%d-%m-%Y %I:%M %p", time.localtime(t))


def live_raw(kwh="1000500.000", v="231.250", a="1.200", t=None, mtr="SA0000001"):
    t = t or meter_clock(-10)
    return {"mtrNumber": mtr, "mtrTime": t, "phase_current": a, "kwh": kwh, "maxkwh": str(float(kwh) / 1000) if kwh.replace(".", "").isdigit() else kwh, "maxkvah": "1100.250",
            "power_voltage": v, "md_kw": "1.900", "kwh_exp": "0.000"}


WEEK_RAW = {"count": None, "consumptionList": [
    {"cdate": "2026-12-03 00:00:00.0", "import_reading": "995.000", "import_consumption": "5.500", "export_reading": "null",
     "export_consumption": "null", "amount": "0", "kno": A},
    {"cdate": "2026-12-02 00:00:00.0", "import_reading": "989.500", "import_consumption": "6.000", "export_reading": "null",
     "export_consumption": "null", "amount": "0", "kno": A},
    {"cdate": "bad", "import_consumption": "1"}]}


# the portal's extras, in its own layouts (newest first, columns of strings); documentation numbers
PROFILE_RAW = {"loadProfileList": [
    {"meterNo": "SA0000001", "timeBlock": "00:30", "blockConsumptionKWH": "0.900", "blockDemondKW": "3.600", "systemPF": "0.95"},
    {"meterNo": "SA0000001", "timeBlock": "00:15", "blockConsumptionKWH": "0.115", "blockDemondKW": "0.460", "systemPF": "0.65"},
    {"meterNo": "SA0000001", "timeBlock": "bad", "blockConsumptionKWH": "1"}]}
DAYS_RAW = {"today": {"date": ["2026-12-04", "2026-12-03"], "kvah": ["3.910", "5.983"], "kwh": ["2.837", "4.783"],
                      "kva": ["0.716", "0.308"], "kw": ["0.496", "0.300"], "sanctionLoad": ["4.0000000", "4.0000000"]},
            "previouse": {"date": ["2026-11-04"], "kvah": ["7.845"], "kwh": ["6.601"], "kva": ["0.512"], "kw": ["0.480"],
                          "sanctionLoad": ["4.0000000"]}}
MONTHS_RAW = {"currentYear": {"date": ["2026-12-01", "2026-11-01"], "kvah": ["23.080", "224.287"], "kwh": ["18.165", "184.534"],
                              "kva": ["1.004", "2.616"], "kw": ["0.972", "2.608"], "sanctionLoad": ["4.0000000", "4.0000000"]},
              "previousYear": {"date": ["2025-11-01"], "kvah": ["200.0"], "kwh": ["170.0"], "kva": ["4.4"], "kw": ["4.3"],
                               "sanctionLoad": ["4.0000000"]}}


class FakeHPSEBL:
    """Answers like ios.hpseb.in and the Apraava portal. Knobs below change its behaviour; `calls` records paths."""

    def __init__(self):
        self.calls, self.cookies = [], requests.cookies.RequestsCookieJar()
        self.version, self.login_ok = "VALID", True
        self.connections = [(A, "Home"), (B, "Shop"), (C3, "Farm")]
        self.smart = {A, B}             # connections with a smart meter
        self.redirect_once = {"coninfo.php"}   # answered 302 the first time after a login (as the real one does)
        self.session_dead = False       # every ios call after login -> 302 (session expired)
        self.portal_401 = 0             # this many portal API calls are refused
        self.exp_ms = (time.time() + 600) * 1000
        self.live = {A: live_raw(), B: live_raw("500000.000", "238.000", "0.500", mtr="SA0000002")}
        self.tokens_issued = 0
        self.fail_paths = set()         # portal paths answered with HTTP 500
        self.entry_msg = {}             # conid -> smart-meter-entry.php answers status=false with this msg
        self.profile_days = []          # the dates getLoadProfile was asked for
        self.profile_for = {time.strftime("%Y-%m-%d"), time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))}

    def request(self, method, url, data=None, json=None, headers=None, **kw):
        u = urlsplit(url)
        path = u.path
        self.calls.append(path.rsplit("/", 1)[-1] if path.startswith("/ios/") else path)
        r = requests.Response()
        r.url, r.encoding = url, "utf-8"
        def answer(code, body):
            r.status_code = code
            r._content = (body if isinstance(body, str) else __import__("json").dumps(body)).encode()
            return r
        if u.netloc == "ios.hpseb.in":
            name = path.rsplit("/", 1)[-1]
            assert headers["User-Agent"].startswith("HPSEBL/")
            if name == "vc.php":
                assert data == {"appVersion": H.APP_VERSION}
                return answer(200, self.version)
            if name == "login.php":
                assert set(data) == {"email", "password"}
                if data != {"email": MOBILE, "password": PASSWORD} or not self.login_ok:
                    return answer(200, "Invalid Credentials")
                self.cookies.set("PHPSESSID", "s1")
                self.pending = set(self.redirect_once)
                return answer(200, "Login Successfully,Test User,1234")
            if self.session_dead or name in getattr(self, "pending", set()):
                getattr(self, "pending", set()).discard(name)
                r.headers["location"] = "index.php"
                return answer(302, "")
            if name == "coninfo.php":
                return answer(200, "".join(f"<option value='{c}'>{c}-{l}</option>" for c, l in self.connections))
            if name == "smart-meter-entry.php":
                assert data["userMob"] == MOBILE
                if data["loginID"] in self.entry_msg:
                    return answer(200, {"status": False, "msg": self.entry_msg[data["loginID"]]})
                ok = data["loginID"] in self.smart
                return answer(200, {"status": ok, "msg": "Success" if ok else "No smart meter", "data": {"provider": "APRAAVA"}})
            if name == "jwt-token.php":
                self.tokens_issued += 1
                return answer(200, {"tokens": [{"token": jwt(self.exp_ms), "code": 0}], "durl": PORTAL, "source": "HP"})
        if url.startswith(PORTAL):
            return answer(404, "<title>HTTP Status 404 – Not Found</title>")
        if url.startswith(PORTAL_API):
            assert headers["Origin"] == PORTAL and json is not None
            if path == H.DASHBOARD_PATH:
                assert "token" in json and "Authorization" not in headers
                return answer(200, {"kno": self.current_kno(json), "customerName": "TEST USER", "mtrno": "SA0000001",
                                    "mtrmake": "Example", "phase": "1", "meterType": "postpaid",
                                    "jwtToken": jwt(self.exp_ms), "tariffType": "T1"})
            assert headers["Authorization"].startswith("Bearer ")
            if self.portal_401:
                self.portal_401 -= 1
                return answer(401, {})
            if path == H.LIVE_PATH:
                return answer(200, self.live[json["kno"]])
            if path in self.fail_paths:
                return answer(500, {"error": "server"})
            if path == H.WEEK_PATH:
                return answer(200, WEEK_RAW)
            if path == H.PROFILE_PATH:
                assert re.fullmatch(r"\d{4}-\d\d-\d\d", json["date"])
                self.profile_days.append(json["date"])
                return answer(200, PROFILE_RAW if json["date"] in self.profile_for else {"status": "NO DATA"})
            if path == H.DAYS_PATH:
                return answer(200, DAYS_RAW)
            if path == H.MONTHS_PATH:
                return answer(200, MONTHS_RAW)
            if path == H.BILL_PATH:
                if not json.get("mtrno"):
                    return answer(400, {"status": "Failed", "message": "KNO and Meter Number are required parameters."})
                return answer(200, {"predictiveBillAmount": "620.284", "estimatedEnergyConsumption": "159.867", "status": "Success"})
        return answer(404, "")

    def current_kno(self, _):
        # the portal answers for the connection whose entry came last
        last = [c for c in self.calls if c == "smart-meter-entry.php"]
        return self.last_conid if last else None

    def wrap(self):
        """A requests.Session look-alike for hpsebl.Client."""
        fake = self

        class S:
            cookies = fake.cookies

            def request(self, method, url, data=None, json=None, headers=None, **kw):
                if url.endswith("smart-meter-entry.php"):
                    fake.last_conid = data["loginID"]
                return fake.request(method, url, data=data, json=json, headers=headers, **kw)
        return S()


def client(fake=None):
    fake = fake or FakeHPSEBL()
    return H.Client(MOBILE, PASSWORD, session=fake.wrap()), fake


# ---------------------------------------------------------------- hpsebl: parsing
@ddt
class Parsing(unittest.TestCase):
    @data((jwt(1796000000000), 1796000000.0), (jwt(1796000000), 1796000000.0), ("not.a-jwt", None), ("", None),
          (None, None), (base64.urlsafe_b64encode(b'{}').decode() + "." + base64.urlsafe_b64encode(b'{"exp": "x"}').decode() + ".s", None))
    @unpack
    def test_jwt_expiry(self, tok, want):
        self.assertEqual(H.jwt_expiry(tok), want)

    @data(("230.125", 230.125), ("null", None), ("", None), ("NA", None), (None, None), (5, 5.0), (True, None), (" 1.5 ", 1.5), ("abc", "abc"))
    @unpack
    def test_num(self, v, want):
        self.assertEqual(H.num(v), want)

    @data(("04-12-2026 10:00 PM", (2026, 12, 4, 22, 0)), ("04-12-2026 12:05 AM", (2026, 12, 4, 0, 5)),
          ("04-12-2026 13:30", (2026, 12, 4, 13, 30)), ("2026-12-04 07:15:00", (2026, 12, 4, 7, 15)), ("garbage", None), (None, None))
    @unpack
    def test_meter_time(self, raw, want):
        got = H.meter_time(raw)
        self.assertEqual(None if got is None else time.localtime(got)[:5], want)

    @data(("<option value='111'>111-Home</option><option value='222'>222-Shop</option>", [("111", "Home"), ("222", "Shop")]),
          ("<option value='111'>111-Home</option><option value='111'>111-Home</option>", [("111", "Home")]),
          ('<option value="333" selected>333 - Farm house</option>', [("333", "Farm house")]),
          ("<option value='444'>Other label</option>", [("444", "Other label")]), ("", []), (None, []))
    @unpack
    def test_connections(self, html, want):
        self.assertEqual(H.parse_connections(html), want)

    @data((live_raw(), {"kwh": 1000.5, "v": 231.25, "a": 1.2, "va": 277.5, "meter": "SA0000001", "md_kw": 1.9, "kvah": 1100.25}),
          # the real portal: kwh and kwh_exp in Wh; maxkwh is the same register in kWh; maxkvah the kVAh register
          ({"kwh": "3841995.000", "maxkwh": "3841.995", "maxkvah": "4363.863", "kwh_exp": "1500.000"},
           {"kwh": 3841.995, "kwh_export": 1.5, "kvah": 4363.863}),
          ({"kwh": "null", "maxkwh": "3841.995"}, {"kwh": 3841.995}),
          (live_raw(v="null"), {"v": None, "va": None, "a": 1.2}),
          (live_raw(kwh="abc"), {"kwh": None}),
          ({}, {"kwh": None, "v": None, "va": None, "ts": None, "meter": None, "kvah": None}))
    @unpack
    def test_reading(self, raw, want):
        got = H.reading(raw, fetched=1)
        for k, v in want.items():
            self.assertEqual(got[k], v, k)
        self.assertEqual(got["fetched"], 1)

    @data(("https://h.example:8443", "https://h.example:5443"), ("https://h.example:8443/", "https://h.example:5443"),
          ("https://h.example", "https://h.example:5443"))
    @unpack
    def test_api_base(self, page, want):
        self.assertEqual(H.api_base(page), want)

    def test_week_sorted_and_bad_rows_dropped(self):
        w = H.week(WEEK_RAW)
        self.assertEqual([r["day"] for r in w], ["2026-12-02", "2026-12-03"])
        self.assertEqual((w[1]["kwh"], w[1]["reading"], w[1]["export_kwh"]), (5.5, 995.0, None))
        self.assertEqual(H.week({}), [])


# ---------------------------------------------------------------- hpsebl: the login flow
@ddt
class ClientFlow(unittest.TestCase):
    def test_full_flow_order(self):
        c, f = client()
        r = c.live(A)
        self.assertEqual(f.calls, ["vc.php", "login.php", "smart-meter-entry.php", "jwt-token.php", H.DASHBOARD_PATH, H.LIVE_PATH])
        self.assertEqual((r["kwh"], r["v"]), (1000.5, 231.25))
        self.assertEqual(c.info(A)["mtrno"], "SA0000001")

    def test_connections_repeat_after_302(self):
        c, f = client()
        self.assertEqual(c.connections(), [(A, "Home"), (B, "Shop"), (C3, "Farm")])
        self.assertEqual(f.calls.count("coninfo.php"), 2, "first answer was a 302, the app repeats the call")

    def test_one_login_serves_every_meter_each_with_its_token(self):
        c, f = client()
        c.live(A), c.live(B), c.live(A), c.live(B)
        self.assertEqual(f.calls.count("login.php"), 1)
        self.assertEqual(f.tokens_issued, 2, "one portal token per connection, reused while valid")
        self.assertEqual(c.live(B)["v"], 238.0)

    def test_expiring_token_is_renewed_without_a_new_login(self):
        c, f = client()
        f.exp_ms = (time.time() + H.TOKEN_MARGIN_S - 5) * 1000
        c.live(A)
        c.live(A)
        self.assertEqual((f.tokens_issued, f.calls.count("login.php")), (2, 1))

    @data((1, 1), (2, None))
    @unpack
    def test_refused_token_is_renewed_once(self, refusals, ok):
        c, f = client()
        c.live(A)
        f.portal_401 = refusals
        if ok:
            self.assertEqual(c.live(A)["kwh"], 1000.5)
        else:
            with self.assertRaises(H.AuthError):
                c.live(A)

    def test_dead_session_logs_in_again(self):
        c, f = client()
        c.live(A)
        c.portals.clear()
        f.session_dead = True
        orig = f.request

        def heal(*a, **k):
            if urlsplit(a[1]).path.endswith("login.php"):
                f.session_dead = False
            return orig(*a, **k)
        f.request = heal
        self.assertEqual(c.live(A)["kwh"], 1000.5)
        self.assertEqual(f.calls.count("login.php"), 2)

    @data(("version", "OLD", "no longer accepts app version"), ("login_ok", False, "wrong mobile number or password"))
    @unpack
    def test_login_refused(self, knob, value, msg):
        c, f = client()
        setattr(f, knob, value)
        with self.assertRaises(H.AuthError) as cm:
            c.live(A)
        self.assertIn(msg, str(cm.exception))
        self.assertNotIn(PASSWORD, str(cm.exception))

    def test_no_smart_meter(self):
        c, _ = client()
        with self.assertRaises(H.NoMeter):
            c.live(C3)

    @data(("SOAP API Error: Operation timed out after 20000 milliseconds with 0 bytes received", H.EntryFailed),
          ("Service Unavailable", H.EntryFailed), ("Please try again later", H.EntryFailed),
          ("Connection refused", H.EntryFailed), ("Timeout", H.EntryFailed), ("Internal Server Error", H.EntryFailed),
          ("No smart meter", H.NoMeter), ("No smart meter connected", H.NoMeter), ("", H.NoMeter), (None, H.NoMeter),
          ("Not a smart meter consumer", H.NoMeter))
    @unpack
    def test_entry_refusal_kind(self, msg, kind):
        ex = H.entry_refusal(msg)
        self.assertIs(type(ex), kind)
        self.assertEqual(isinstance(ex, H.AuthError), kind is H.NoMeter, "a backend failure is not a refused login")

    def test_entry_refusal_message_is_bounded(self):
        self.assertLess(len(str(H.entry_refusal("SOAP error " + "x" * 5000))), 300)

    @data(("SOAP API Error: Operation timed out after 20000 milliseconds", H.EntryFailed), ("No smart meter", H.NoMeter))
    @unpack
    def test_live_raises_by_entry_answer(self, msg, kind):
        c, f = client()
        f.entry_msg[A] = msg
        with self.assertRaises(kind):
            c.live(A)
        self.assertEqual(f.calls.count("login.php"), 1, "no second login for an entry refusal")

    @data("http://evil.example", "https://x.example/path", "javascript:alert(1)")
    def test_unexpected_portal_address_refused(self, durl):
        c, f = client()
        orig = f.request

        def bad(*a, **k):
            r = orig(*a, **k)
            if a[1].endswith("jwt-token.php"):
                r._content = json.dumps({"tokens": [{"token": jwt(f.exp_ms)}], "durl": durl}).encode()
            return r
        f.request = bad
        with self.assertRaises(H.AuthError):
            c.live(A)

    @data(("", PASSWORD), (MOBILE, ""))
    @unpack
    def test_needs_credentials(self, mobile, pw):
        with self.assertRaises(H.AuthError):
            H.Client(mobile, pw)


# ---------------------------------------------------------------- meter: daily totals, alerts, text
def row(cid, ts, kwh, v=230.0):
    return {"conid": cid, "ts": ts, "fetched": ts, "kwh": kwh, "v": v, "a": 1.0, "va": v, "md_kw": 1.0, "kwh_export": 0.0}


def at(day, hh, mm=0):
    return time.mktime(time.strptime(f"{day} {hh:02d}:{mm:02d}", "%Y-%m-%d %H:%M"))


@ddt
class Daily(unittest.TestCase):
    @data(([("2026-12-01", 0, 100.0), ("2026-12-01", 23, 105.0)], "2026-12-03", [("2026-12-01", 5.0, True)]),
          ([("2026-12-01", 22, 100.0), ("2026-12-02", 8, 103.0), ("2026-12-02", 23, 110.0), ("2026-12-03", 9, 112.5)],
           "2026-12-03", [("2026-12-01", 0.0, True), ("2026-12-02", 10.0, True), ("2026-12-03", 2.5, False)]),
          ([("2026-12-02", 23, 110.0), ("2026-12-01", 22, 100.0)], "2026-12-05", [("2026-12-01", 0.0, True), ("2026-12-02", 10.0, True)]),
          ([("2026-12-01", 10, 100.0), ("2026-12-02", 10, 90.0)], "2026-12-05", [("2026-12-01", 0.0, True), ("2026-12-02", None, True)]),
          ([], "2026-12-05", []))
    @unpack
    def test_daily(self, readings, today, want):
        rows = [row(A, at(d, h), k) for d, h, k in readings] + [row(B, at("2026-12-01", 1), 1.0)]
        got = M.daily(rows, A, 31, at(today, 12))
        self.assertEqual([(x["day"], x["kwh"], x["complete"]) for x in got], want)

    def test_today_kwh(self):
        rows = [row(A, at("2026-12-02", 23), 110.0), row(A, at("2026-12-03", 9), 112.25)]
        self.assertEqual(M.today_kwh(rows, A, at("2026-12-03", 12)), 2.25)
        self.assertIsNone(M.today_kwh(rows, A, at("2026-12-04", 12)))

    # NOC readings only from today: the portal's yesterday (start reading + use) is where today began
    @data(([("2026-12-04", 22, 3793.338)], [{"day": "2026-12-03", "reading": 3784.899, "kwh": 4.825}], 3.614),
          ([("2026-12-04", 9, 100.0), ("2026-12-04", 22, 103.5)], [{"day": "2026-12-03", "reading": 95.0, "kwh": 4.0}], 4.5),
          ([("2026-12-04", 22, 100.0)], [{"day": "2026-12-02", "reading": 90.0, "kwh": 4.0}], 0.0),   # no yesterday: own first reading
          ([("2026-12-04", 22, 100.0)], [{"day": "2026-12-03", "reading": None, "kwh": 4.0}], 0.0),
          ([("2026-12-04", 22, 100.0)], [{"day": "2026-12-03", "reading": 99.0, "kwh": 4.0}], 0.0),    # portal ahead: not trusted
          ([("2026-12-03", 23, 98.0), ("2026-12-04", 22, 100.0)], [{"day": "2026-12-03", "reading": 90.0, "kwh": 4.0}], 2.0))  # own data wins
    @unpack
    def test_today_from_portal_yesterday(self, readings, week, want):
        rows = [row(A, at(d, h), k) for d, h, k in readings]
        self.assertEqual(M.today_kwh(rows, A, at("2026-12-04", 23), week), want)

    @data((199.9, "low"), (200, "ok"), (250, "ok"), (250.1, "high"), (None, None), ("x", None))
    @unpack
    def test_volt_state(self, v, want):
        self.assertEqual(M.volt_state(v, M.settings({})), want)


CFG = M.settings({"enabled": True, "confirm_readings": 2, "stale_h": 3, "fail_alert_min": 60})


@ddt
class Alerts(unittest.TestCase):
    """Each case: steps of (minute, voltage or 'fail', meter age in hours, new reading?) -> the alert words sent."""

    @data(("brief dip is quiet", [(0, 230, 0, True), (10, 190, 0, True), (20, 230, 0, True)], []),
          ("low twice alerts once, then recovers", [(0, 190, 0, True), (10, 188, 0, True), (20, 189, 0, True),
                                                    (30, 231, 0, True), (40, 232, 0, True)], ["Voltage low", "back to normal"]),
          ("high", [(0, 260, 0, True), (10, 262, 0, True)], ["Voltage high"]),
          ("same old reading counts once", [(0, 190, 0, True), (10, 190, 0, False), (20, 190, 0, False)], []),
          ("silent meter", [(0, 230, 4, False), (10, 230, 5, False), (20, 230, 0, True)], ["hasn't reported", "reporting again"]),
          ("failures alert after the limit only", [(0, "fail", 0, False), (30, "fail", 0, False), (61, "fail", 0, False),
                                                   (90, "fail", 0, False), (100, 230, 0, True)], ["failing", "work again"]),
          ("short failure is quiet", [(0, "fail", 0, False), (30, 230, 0, True)], []))
    @unpack
    def test_sequence(self, _name, steps, want):
        alerts, sent, t0 = {}, [], 1_800_000_000
        for minute, v, age_h, new in steps:
            now = t0 + minute * 60
            result = RuntimeError("portal down") if v == "fail" else {"v": v, "ts": now - age_h * 3600}
            sent += M.check(alerts, A, "Home (…0001)", result, CFG, "Test NOC", now, new)
        self.assertEqual(len(sent), len(want), sent)
        for msg, word in zip(sent, want):
            self.assertIn(word, msg)
            self.assertIn("Home (…0001)", msg)

    def test_message_is_escaped(self):
        sent = M.check({}, A, "<b>x</b>", RuntimeError("<script>"), M.settings({"fail_alert_min": 10}), "S&S", 0, False)
        sent += M.check({A: {"volt": "ok", "cand": None, "streak": 0, "stale": False, "fail_since": 0, "fail_sent": False}},
                        A, "<b>x</b>", RuntimeError("<script>"), M.settings({"fail_alert_min": 10}), "S&S", 900, False)
        self.assertTrue(sent)
        self.assertIn("&lt;script&gt;", sent[0])
        self.assertIn("S&amp;S", sent[0])


class Views(unittest.TestCase):
    def setUp(self):
        now = at("2026-12-03", 22, 15)
        self.now = now
        last = {"meter": "SA0000001", "ts": at("2026-12-03", 22), "kwh": 112.5, "kwh_export": 0.0, "v": 231.0, "a": 1.25,
                "va": 288.8, "md_kw": 1.9, "kvah": None, "fetched": now}
        state = {"meters": {A: {"label": "Home", "last": last, "info": {"mtrno": "SA0000001"},
                                "week": H.week(WEEK_RAW), "error": None},
                            C3: {"label": "Farm", "no_meter_at": now, "error": "no smart meter"}},
                 "alerts": {}, "checked_at": now}
        rows = [row(A, at("2026-12-02", 23), 110.0), row(A, at("2026-12-03", 22), 112.5)]
        self.v = M.view(state, rows, M.settings({"enabled": True, "names": {A: "House"}}), now)

    def test_view(self):
        m = {x["id"]: x for x in self.v["meters"]}
        self.assertEqual(m[A]["label"], "House (…0001)")
        self.assertEqual((m[A]["today_kwh"], m[A]["age_s"], m[A]["volt"]), (2.5, 900, "ok"))
        self.assertTrue(m[C3]["no_meter"])
        self.assertNotIn("HPSEBL_PASSWORD", json.dumps(self.v))

    def test_text(self):
        t = M.text(self.v, "Test NOC", self.now)
        for want in ("House (…0001)", "112.5 kWh total", "today 2.50 kWh", "231 V", "1.25 A", "~289 VA", "15m ago", "12-03 5.5"):
            self.assertIn(want, t)
        self.assertNotIn("Farm", t, "connections without a smart meter are left out")

    def test_text_when_off_or_not_set(self):
        self.assertIn("off", M.text({**self.v, "enabled": False}, "X"))
        self.assertIn("not set", M.text({**self.v, "configured": False}, "X"))

    def test_samples_skip_meterless(self):
        names = {s[1]["conid"] for s in M.samples(self.v)}
        self.assertEqual(names, {A})


# ---------------------------------------------------------------- the collector
class FakeNoc:
    def __init__(self, var, cfg, creds=(MOBILE, PASSWORD)):
        self.VAR, self.C, self.SITE_NAME = var, {"meter": cfg}, "Test NOC"
        self.E = {"HPSEBL_MOBILE": creds[0], "HPSEBL_PASSWORD": creds[1]}
        self.TG = self
        self.queued = []
        self.tail_jsonl = noc.tail_jsonl

    def queue(self, m):
        self.queued.append(m)


@ddt
class Collector(unittest.TestCase):
    def make(self, cfg=None, creds=(MOBILE, PASSWORD)):
        self.fake = FakeHPSEBL()
        self.noc = FakeNoc(Path(tempfile.mkdtemp()), {"enabled": True, **(cfg or {})}, creds)
        return M.Collector(self.noc, client_factory=lambda m, p: H.Client(m, p, session=self.fake.wrap()))

    def test_reads_every_smart_meter_and_logs_new_readings_once(self):
        col = self.make()
        col.step(now=time.time())
        col.step(now=time.time() + 600)          # same meter time: nothing new
        self.fake.live[A] = live_raw(kwh="1001000.000", t=meter_clock(-5))
        col.step(now=time.time() + 1200)
        lines = [json.loads(l) for l in (self.noc.VAR / "meter.jsonl").read_text().splitlines()]
        self.assertEqual([(l["conid"], l["kwh"]) for l in lines], [(A, 1000.5), (B, 500.0), (A, 1001.0)])
        v = col.view()
        m = {x["id"]: x for x in v["meters"]}
        self.assertEqual((m[A]["name"], m[B]["name"]), ("Home", "Shop"))
        self.assertTrue(m[C3]["no_meter"])
        self.assertEqual(len(m[A]["week"]), 2)

    def test_meterless_connection_is_asked_again_only_later(self):
        col = self.make()
        t = time.time()
        col.step(now=t)
        n = self.fake.calls.count("smart-meter-entry.php")
        col.client.portals.clear()
        col.step(now=t + 600)
        self.assertEqual(self.fake.calls.count("smart-meter-entry.php") - n, 2, "only A and B again")
        col.client.portals.clear()
        col.step(now=t + M.NO_METER_RETRY_S + 1)
        self.assertEqual(self.fake.calls.count("smart-meter-entry.php") - n, 5, "C3 asked again after the retry time")

    @data(1, 3)
    def test_entry_timeout_is_a_failed_read_not_no_meter(self, steps):
        """2026-12-18: HPSEBL's SOAP time-out parked a working meter as "no smart meter" for 6 hours."""
        col = self.make({"fail_alert_min": 10})
        t = time.time()
        col.step(now=t)
        self.fake.entry_msg[A] = "SOAP API Error: Operation timed out after 20000 milliseconds with 0 bytes received"
        for i in range(steps):
            col.client.portals.clear()
            n = self.fake.calls.count("smart-meter-entry.php")
            col.step(now=t + 600 * (i + 1))
            self.assertEqual(self.fake.calls.count("smart-meter-entry.php") - n, 2, "A asked again every read")
        m = {x["id"]: x for x in col.view()["meters"]}
        self.assertFalse(m[A]["no_meter"])
        self.assertIn("timed out", m[A]["error"])
        self.assertEqual(any("failing" in q for q in self.noc.queued), steps * 600 >= 600 * 2,
                         "the failing-read alert after fail_alert_min")
        del self.fake.entry_msg[A]
        self.fake.live[A] = live_raw(kwh="1002000.000", t=meter_clock(-1))
        col.client.portals.clear()
        col.step(now=t + 600 * (steps + 1))
        m = {x["id"]: x for x in col.view()["meters"]}
        self.assertIsNone(m[A]["error"])
        self.assertEqual(m[A]["last"]["kwh"], 1002.0)

    def test_only_the_chosen_connections(self):
        col = self.make({"connections": [B]})
        col.step()
        self.assertNotIn("coninfo.php", self.fake.calls)
        self.assertEqual([x["id"] for x in col.view()["meters"]], [B])

    def test_state_survives_a_restart(self):
        col = self.make()
        col.step()
        again = M.Collector(self.noc, client_factory=lambda m, p: H.Client(m, p, session=self.fake.wrap()))
        self.assertEqual(again.view()["meters"][0]["last"]["kwh"], 1000.5)
        self.assertEqual(len(again.rows), 2)

    def test_low_voltage_reaches_telegram(self):
        col = self.make({"demand_pct": 0})   # the fake load profile would also send demand alerts
        for i, t in enumerate([meter_clock(-5), meter_clock(-1)]):
            self.fake.live[A] = live_raw(v="185.000", t=t)
            col.step(now=time.time() + i * 600)
        self.assertEqual(len(self.noc.queued), 1)
        self.assertIn("Voltage low: 185 V", self.noc.queued[0])

    def test_missing_credentials(self):
        col = self.make(creds=("", ""))
        with self.assertRaises(H.AuthError):
            col.step()
        self.assertFalse(col.view()["configured"])

    def test_login_failure_alert_and_recovery(self):
        col = self.make({"fail_alert_min": 10})
        t = time.time()
        col.login_failed(H.AuthError("refused"), t)
        col.login_failed(H.AuthError("refused"), t + 700)
        col.login_ok()
        self.assertEqual(len(self.noc.queued), 2)
        self.assertIn("failing", self.noc.queued[0])
        self.assertIn("work again", self.noc.queued[1])

    def test_new_credentials_make_a_new_client(self):
        col = self.make()
        col.step()
        first = col.client
        self.noc.E["HPSEBL_PASSWORD"] = "other"
        col.get_client()
        self.assertIsNot(col.client, first)


# ---------------------------------------------------------------- the portal's extras
@ddt
class Extras(unittest.TestCase):
    def test_load_profile_oldest_first_bad_blocks_dropped(self):
        got = H.load_profile(PROFILE_RAW, "2026-12-04")
        self.assertEqual([(b["time"], b["kw"], b["kwh"], b["pf"]) for b in got], [("00:15", 0.46, 0.115, 0.65), ("00:30", 3.6, 0.9, 0.95)])
        self.assertEqual(time.localtime(got[0]["ts"])[:5], (2026, 12, 4, 0, 15))

    @data(({"status": "NO DATA"}, []), ({}, []), (None, []),
          ({"loadProfileList": [{"timeBlock": "10:00", "blockDemondKW": "null"}, {"timeBlock": "10:00", "blockDemondKW": "1.0"}]},
           [("10:00", 1.0)]))
    @unpack
    def test_load_profile_edges(self, raw, want):
        self.assertEqual([(b["time"], b["kw"]) for b in H.load_profile(raw, "2026-12-04")], want)

    def test_days_merge_both_periods(self):
        got = H.days(DAYS_RAW)
        self.assertEqual([d["day"] for d in got], ["2026-11-04", "2026-12-03", "2026-12-04"])
        self.assertEqual((got[-1]["kwh"], got[-1]["kw"], got[-1]["kvah"], got[-1]["sanction_kw"]), (2.837, 0.496, 3.91, 4.0))

    def test_months_merge_both_years(self):
        got = H.months(MONTHS_RAW)
        self.assertEqual([m["month"] for m in got], ["2025-11", "2026-11", "2026-12"])
        self.assertEqual((got[0]["kw"], got[-1]["kwh"]), (4.3, 18.165))

    @data(({"predictiveBillAmount": "620.284", "estimatedEnergyConsumption": "159.867", "status": "Success"}, {"amount": 620.284, "kwh": 159.867}),
          ({"predictiveBillAmount": "0.000", "estimatedEnergyConsumption": "68.851", "status": "Success"}, {"amount": 0.0, "kwh": 68.851}),
          ({"status": "Failed", "message": "KNO and Meter Number are required parameters."}, None),
          ({"status": "Success", "predictiveBillAmount": "null"}, None), (None, None))
    @unpack
    def test_bill(self, raw, want):
        self.assertEqual(H.bill(raw), want)

    def test_client_sends_date_and_meter_number(self):
        c, f = client()
        c.live(A)
        self.assertEqual(len(c.load_profile(A, time.strftime("%Y-%m-%d"))), 2)
        self.assertEqual(c.bill(A), {"amount": 620.284, "kwh": 159.867}, "mtrno comes from the dashboard")
        self.assertEqual(c.days(A)[-1]["day"], "2026-12-04")
        self.assertEqual(c.months(A)[-1]["month"], "2026-12")

    def test_extras_renew_a_taken_token(self):
        c, f = client()
        c.live(A)
        f.portal_401 = 1          # the phone app took the connection's token
        self.assertEqual(c.months(A)[-1]["month"], "2026-12")
        self.assertEqual(f.tokens_issued, 2)


NOW = at("2026-12-04", 12)


def meter_state(blocks, sanction=4.0, day="2026-12-04"):
    return {"profile": [{"time": t, "ts": at(day, int(t[:2]), int(t[3:])), "kw": kw, "kwh": kw / 4, "pf": 0.9} for t, kw in blocks],
            "profile_day": day, "days": [{"day": day, "sanction_kw": sanction}] if sanction else []}


@ddt
class Demand(unittest.TestCase):
    @data(("below the limit", [("10:00", 3.5)], 90, 4.0, 0),
          ("at 90 %", [("10:00", 1.0), ("10:15", 3.6)], 90, 4.0, 1),
          ("over sanctioned", [("10:00", 4.4)], 90, 4.0, 1),
          ("off", [("10:00", 4.4)], 0, 4.0, 0),
          ("no sanctioned load known", [("10:00", 4.4)], 90, None, 0),
          ("2 kW connection", [("10:00", 1.85)], 90, 2.0, 1))
    @unpack
    def test_demand(self, _name, blocks, pct, sanction, sent):
        msgs = M.check_demand({}, A, "Home (…0001)", meter_state(blocks, sanction), M.settings({"demand_pct": pct}), "S", NOW)
        self.assertEqual(len(msgs), sent, msgs)
        if sent:
            self.assertIn("of the sanctioned", msgs[0])

    def test_once_a_day(self):
        alerts, cfg = {}, M.settings({})
        m = meter_state([("10:00", 3.8)])
        self.assertEqual(len(M.check_demand(alerts, A, "x", m, cfg, "S", NOW)), 1)
        self.assertEqual(M.check_demand(alerts, A, "x", meter_state([("10:00", 3.8), ("11:00", 4.5)]), cfg, "S", NOW + 3600), [])
        tomorrow = meter_state([("09:00", 3.9)], day="2026-12-05")
        self.assertEqual(len(M.check_demand(alerts, A, "x", tomorrow, cfg, "S", at("2026-12-05", 10))), 1)

    def test_yesterdays_profile_is_not_today(self):
        m = meter_state([("10:00", 4.4)], day="2026-12-03")
        self.assertEqual(M.check_demand({}, A, "x", m, M.settings({}), "S", NOW), [])

    def test_shares_state_with_the_other_alerts(self):
        alerts = {}
        M.check_demand(alerts, A, "x", meter_state([("10:00", 4.4)]), M.settings({}), "S", NOW)
        M.check(alerts, A, "x", {"v": 230, "ts": NOW}, M.settings({}), "S", NOW, True)   # must not raise
        self.assertEqual(alerts[A]["demand_day"], "2026-12-04")

    @data(([{"sanction_kw": 4.0}], [], 4.0), ([], [{"sanction_kw": 2.0}], 2.0), ([{"sanction_kw": None}], [], None), ([], [], None))
    @unpack
    def test_sanction_kw(self, days_, months_, want):
        self.assertEqual(M.sanction_kw({"days": days_, "months": months_}), want)


class ExtrasCollected(unittest.TestCase):
    def make(self, cfg=None):
        self.fake = FakeHPSEBL()
        self.noc = FakeNoc(Path(tempfile.mkdtemp()), {"enabled": True, **(cfg or {})})
        return M.Collector(self.noc, client_factory=lambda m, p: H.Client(m, p, session=self.fake.wrap()))

    def test_view_has_everything(self):
        col = self.make()
        col.step()
        m = {x["id"]: x for x in col.view()["meters"]}[A]
        self.assertEqual([b["time"] for b in m["profile"]], ["00:15", "00:30"])
        self.assertEqual((m["pf"], m["demand_kw"], m["peak_today"]["kw"], m["sanction_kw"]), (0.95, 3.6, 3.6, 4.0))
        self.assertEqual(m["bill"], {"amount": 620.284, "kwh": 159.867})
        self.assertEqual([x["month"] for x in m["months"]], ["2025-11", "2026-11", "2026-12"])
        self.assertEqual(len(m["portal_days"]), 3)
        self.assertIsNone(m["extra_error"])
        self.assertEqual(len(self.noc.queued), 2, "3.6 kW is 90 % of 4 kW, on both meters")

    def test_failing_extras_keep_the_reading(self):
        col = self.make()
        self.fake.fail_paths = {H.PROFILE_PATH, H.BILL_PATH}
        col.step()
        m = {x["id"]: x for x in col.view()["meters"]}[A]
        self.assertEqual(m["last"]["kwh"], 1000.5)
        self.assertIsNone(m["error"])
        self.assertIn("load profile", m["extra_error"])
        self.assertIn("predicted bill", m["extra_error"])
        self.assertEqual(m["months"][-1]["month"], "2026-12", "the other extras still came")

    def test_yesterday_once_and_slow_extras_every_6h(self):
        col = self.make()
        t = time.time()
        col.step(now=t)
        col.step(now=t + 600)
        yday = time.strftime("%Y-%m-%d", time.localtime(t - 86400))
        self.assertEqual(self.fake.profile_days.count(yday), 2, "once per meter (A and B)")
        months_calls = self.fake.calls.count(H.MONTHS_PATH)
        col.step(now=t + M.WEEK_EVERY_S + 1)
        self.assertEqual(self.fake.calls.count(H.MONTHS_PATH), months_calls + 2)

    def test_page_during_a_read_sees_whole_meters_only(self):
        col = self.make()
        seen = []
        orig = H.Client.load_profile

        def spy(client, cid, day):
            seen.append({m["id"]: (m["last"] is not None, len(m["profile"])) for m in col.view()["meters"]})
            return orig(client, cid, day)
        H.Client.load_profile = spy
        self.addCleanup(setattr, H.Client, "load_profile", orig)
        col.step()
        self.assertTrue(seen)
        for snap in seen:
            for cid, (has_reading, blocks) in snap.items():
                self.assertFalse(has_reading and not blocks and cid == B and snap.get(A) == (False, 0),
                                 "a meter shows up only once its whole read is done")
        first = seen[0]
        self.assertFalse(first.get(A, (False, 0))[0], "A's reading is not visible while A is still being read")

    def test_text_and_metrics(self):
        col = self.make()
        col.step()
        v = col.view()
        t = M.text(v, "S")
        for want in ("last 15 min: 3.60 kW · PF 0.95 (to 00:30)", "peak today 3.60 kW at 00:30 of 4 kW sanctioned", "bill this month ~₹620 (≈160 kWh)"):
            self.assertIn(want, t)
        names = {s[0] for s in M.samples(v)}
        for want in ("noc_meter_power_factor", "noc_meter_demand_kw", "noc_meter_sanctioned_kw", "noc_meter_predicted_bill_inr",
                     "noc_meter_peak_today_kw", "noc_meter_month_peak_kw", "noc_meter_predicted_month_kwh"):
            self.assertIn(want, names)


# ---------------------------------------------------------------- wiring: API, settings, /metrics, bot
API = TestClient(noc.app)


@ddt
class Wiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert API.post("/login", data={"user": "admin", "password": "test-pass"}, follow_redirects=False).status_code == 303

    def setUp(self):
        noc.C.pop("meter", None)
        for k in ("HPSEBL_MOBILE", "HPSEBL_PASSWORD"):
            noc.E.pop(k, None)
        (ETC / "secrets.env").write_text(SECRETS)
        self.fake = FakeHPSEBL()
        noc.METER.client = None
        noc.METER.state, noc.METER.rows = {"meters": {}, "alerts": {}}, []
        noc.METER.client_factory = lambda m, p: H.Client(m, p, session=self.fake.wrap())
        self.logins = []
        self.orig_check = H.check_login

        def check(m, p, timeout=20):
            self.logins.append(m)
            if (m, p) != (MOBILE, PASSWORD):
                raise H.AuthError("HPSEBL refused the login: wrong mobile number or password?")
            return [(A, "Home"), (B, "Shop")]
        H.check_login = check
        self.addCleanup(setattr, H, "check_login", self.orig_check)

    def act(self, params):
        r = API.post("/api/actions/preview", json={"kind": "settings_meter", "params": params})
        if r.status_code != 200:
            return r.status_code, r.json()
        p = r.json()
        return 200, p, API.post("/api/actions/confirm", json={"id": p["id"]}).json()

    def test_needs_login(self):
        self.assertEqual(TestClient(noc.app).get("/api/meter").status_code, 401)

    def test_off_by_default(self):
        v = API.get("/api/meter").json()
        self.assertEqual((v["enabled"], v["configured"], v["meters"]), (False, False, []))
        self.assertEqual(API.post("/api/meter/read").status_code, 409)

    def test_set_up_then_read(self):
        got = self.act({"enabled": True, "mobile": MOBILE, "password": PASSWORD, "names": {A: "House"}})
        self.assertEqual(got[0], 200, got)
        detail = "\n".join(got[1]["detail"])
        self.assertIn("HPSEBL login tested: OK, 2 connection(s)", detail)
        self.assertIn("HPSEBL password: will be replaced", detail)
        self.assertNotIn(PASSWORD, json.dumps(got))
        self.assertNotIn(MOBILE, json.dumps(got))
        env = (ETC / "secrets.env").read_text()
        self.assertIn(f"HPSEBL_MOBILE={MOBILE}\n", env)
        self.assertIn(f"HPSEBL_PASSWORD={PASSWORD}\n", env)
        self.assertEqual(json.loads((ETC / "config.json").read_text())["meter"]["names"], {A: "House"})
        self.assertNotIn(PASSWORD, (VAR / "audit.jsonl").read_text())
        noc.METER.step()
        v = API.get("/api/meter").json()
        self.assertTrue(v["configured"] and v["enabled"])
        self.assertEqual({m["id"]: m["label"] for m in v["meters"]}[A], "House (…0001)")
        self.assertEqual(API.post("/api/meter/read").json(), {"ok": True})
        s = API.get("/api/settings").json()["meter"]
        self.assertEqual((s["mobile_set"], s["password_set"]), (True, True))
        self.assertNotIn(PASSWORD, json.dumps(s))

    def test_metrics_and_bot(self):
        self.act({"enabled": True, "mobile": MOBILE, "password": PASSWORD})
        noc.METER.step()
        text = API.get("/metrics", headers={"Authorization": "Bearer m3tr1cs"}).text
        self.assertIn(f'noc_meter_kwh_total{{conid="{A}",name="Home (…0001)",meter="SA0000001"}} 1000.5', text)
        self.assertIn("# TYPE noc_meter_kwh_total counter", text)
        reply = noc.TG.cmd_meter("")
        self.assertIn("1000.5 kWh total", reply)
        self.assertIn("/meter", noc.notify.HELP)
        self.assertIn("meter", [c for c, _ in noc.notify.COMMANDS])

    @data(({"mobile": "12345"}, "10 digits"), ({"mobile": "98765abcde"}, "10 digits"),
          ({"enabled": True}, "set the HPSEBL mobile number and password"),
          ({"mobile": MOBILE, "password": "wrong"}, "HPSEBL login test failed"),
          ({"volt_low": 235, "volt_high": 232}, "must be below"), ({"volt_low": 245}, "150-240"), ({"interval_s": 60}, "300-3600"),
          ({"stale_h": 0}, "1-48"), ({"enabled": "yes"}, "on or off"), ({"names": {"abc": "x"}}, "not a connection ID"),
          ({"names": {A: "bad\"quote"}}, "without quotes"), ({"connections": "all"}, "list of connection IDs"),
          ({"password": "a\nb"}, "not valid"), ({"demand_pct": 151}, "0-150"), ({"demand_pct": "x"}, "whole number"),
          ({}, "nothing changed"))
    @unpack
    def test_refused(self, params, msg):
        got = self.act(params)
        self.assertEqual(got[0], 400, got)
        self.assertIn(msg, json.dumps(got[1]))
        self.assertNotIn("HPSEBL_MOBILE", (ETC / "secrets.env").read_text())

    def test_settings_change_without_new_secret_skips_the_login_test(self):
        self.act({"enabled": True, "mobile": MOBILE, "password": PASSWORD})
        self.logins.clear()
        got = self.act({"interval_s": 900})
        self.assertEqual(got[0], 200)
        self.assertEqual(self.logins, [])
        self.assertEqual(noc.C["meter"]["interval_s"], 900)
        self.assertEqual(noc.E["HPSEBL_PASSWORD"], PASSWORD, "an empty password box keeps the current one")


if __name__ == "__main__":
    unittest.main()
