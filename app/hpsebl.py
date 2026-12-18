"""HPSEBL smart electricity meters: the same API the HPSEBL iOS app uses.

  ios.hpseb.in/ios/  vc.php -> login.php -> coninfo.php (the account's connections)
                     smart-meter-entry.php + jwt-token.php (per connection) -> a short-lived token
  Apraava portal     the page is on port 8443 (jwt-token.php's "durl"); its API on the same host, port 5443:
                     getDashboardOnToken (the meter's details + a Bearer token, about 10 minutes)
                     API/getDigitalSinglePhaseMeterData (the latest reading)
                     API/getLastSevenDaysConsumption (daily kWh)

One login on ios.hpseb.in serves every connection on the account; each connection has its own portal token,
renewed when it is about to expire or is refused. The mobile number and password come from secrets.env
(HPSEBL_MOBILE, HPSEBL_PASSWORD) and are never logged.
"""
import base64
import json
import re
import threading
import time
from datetime import datetime

import requests

IOS_BASE = "https://ios.hpseb.in/ios"
DEFAULT_PORTAL = "https://apraavahps-consumerportal.hpseb.co.in:8443"
API_PORT = 5443   # the portal page calls its API on this port of the same host (the page's own port answers 404)
APP_VERSION = "1.0.12"
APP_UA = f"HPSEBL/{APP_VERSION} CFNetwork/3860.700.1 Darwin/25.6.0"
WEB_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) "
          "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148")
ACCEPT_TEXT = "text/plain, */*; q=0.01"
ACCEPT_HTML = "text/html, */*; q=0.01"
ACCEPT_JSON = "application/json, text/javascript, */*; q=0.01"
DASHBOARD_PATH = "/consumerportal/getDashboardOnToken"
LIVE_PATH = "/consumerportal/API/getDigitalSinglePhaseMeterData"
WEEK_PATH = "/consumerportal/API/getLastSevenDaysConsumption"
PROFILE_PATH = "/consumerportal/API/getLoadProfile"           # {"kno", "date": "YYYY-MM-DD"}: 15-minute blocks
DAYS_PATH = "/consumerportal/API/getDayWiseUsageAnalysis"     # about two months of days, with each day's peak demand
MONTHS_PATH = "/consumerportal/API/getMonthWiseUsageAnalysis"  # up to two years of months
BILL_PATH = "/consumerportal/API/getPredictiveBill"           # {"kno", "mtrno"}: this month's predicted bill
TOKEN_MARGIN_S = 60   # renew a portal token this long before it expires
TOKEN_FALLBACK_S = 480  # a token without a readable expiry is used this long


class AuthError(Exception):
    """The login, a connection's portal entry or a token was refused."""


class NoMeter(AuthError):
    """This connection has no smart meter on the portal."""


class EntryFailed(Exception):
    """HPSEBL could not open the connection's meter this time (its own server timed out or failed): try again soon."""


# smart-meter-entry.php answers status=false both for "no smart meter" and when HPSEBL's own backend fails,
# e.g. "SOAP API Error: Operation timed out after 20000 milliseconds with 0 bytes received" (seen 2026-12-18).
TRANSIENT_ENTRY_RE = re.compile(r"time[ds]?[ -]?out|soap|error|exception|try again|unavailable|busy|could not connect|"
                                r"connection (refused|reset|failed|closed)", re.I)


def entry_refusal(msg):
    """The exception for a refused smart-meter-entry.php: NoMeter, or EntryFailed when HPSEBL itself failed."""
    msg = str(msg or "").strip()
    if msg and TRANSIENT_ENTRY_RE.search(msg):
        return EntryFailed(f"HPSEBL could not open this meter right now ({msg[:200]})")
    return NoMeter(f"no smart meter for this connection ({msg[:200] or 'refused'})")


def jwt_expiry(token):
    """A JWT's expiry as Unix seconds, or None. The portal writes it in milliseconds."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        exp = json.loads(base64.urlsafe_b64decode(payload)).get("exp")
    except (AttributeError, IndexError, ValueError):
        return None
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        return None
    return exp / 1000 if exp > 1e11 else float(exp)


def num(value):
    """'230.12' -> 230.12; 'null', '', 'NA', None -> None; other text stays text."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if s in ("", "null", "NA", "None", "-"):
        return None
    try:
        return float(s)
    except ValueError:
        return s


def meter_time(raw):
    """The meter's own clock, '04-12-2026 10:00 PM' -> Unix seconds (local time), or None."""
    if not raw:
        return None
    for fmt in ("%d-%m-%Y %I:%M %p", "%d-%m-%Y %H:%M", "%d-%m-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(str(raw).strip(), fmt).timestamp()
        except ValueError:
            pass
    return None


def api_base(page):
    """'https://host:8443' (the portal page) -> 'https://host:5443' (its API)."""
    return re.sub(r":\d{1,5}$", "", page.rstrip("/")) + f":{API_PORT}"


def parse_connections(html):
    """coninfo.php's <option value='ID'>ID-Label</option> list -> [(id, label)], each id once."""
    out, seen = [], set()
    for cid, text in re.findall(r"<option[^>]*value=['\"](\d+)['\"][^>]*>([^<]*)</option>", html or ""):
        if cid in seen:
            continue
        seen.add(cid)
        label = text.strip()
        if label.startswith(cid):
            label = label[len(cid):].lstrip(" -")
        out.append((cid, label))
    return out


def wh_to_kwh(v):
    return round(v / 1000, 3) if isinstance(v, float) else None


def reading(raw, fetched=None):
    """getDigitalSinglePhaseMeterData -> the NOC's reading (numbers as floats, the meter's time as Unix seconds).

    Units, checked against the portal's daily meter readings: "kwh" and "kwh_exp" are in Wh; "maxkwh" is the same
    import register in kWh and "maxkvah" the apparent-energy register in kVAh (cumulative, despite the names)."""
    v, a = num(raw.get("power_voltage")), num(raw.get("phase_current"))
    va = round(v * a, 1) if isinstance(v, float) and isinstance(a, float) else None
    kwh = wh_to_kwh(num(raw.get("kwh")))
    if kwh is None:
        kwh = num(raw.get("maxkwh"))
    out = {"meter": raw.get("mtrNumber"), "ts": meter_time(raw.get("mtrTime")), "kwh": kwh,
           "kwh_export": wh_to_kwh(num(raw.get("kwh_exp"))), "v": v, "a": a, "va": va, "md_kw": num(raw.get("md_kw")),
           "kvah": num(raw.get("maxkvah")), "fetched": fetched if fetched is not None else time.time()}
    for k in ("kwh", "kwh_export", "v", "a", "md_kw", "kvah"):
        if not isinstance(out[k], float):
            out[k] = None
    return out


def week(raw):
    """getLastSevenDaysConsumption -> [{"day": "YYYY-MM-DD", "kwh", "reading", "export_kwh", "amount"}], oldest first."""
    rows = []
    for r in (raw or {}).get("consumptionList") or []:
        day = str(r.get("cdate") or "")[:10]
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", day):
            continue
        rows.append({"day": day, "kwh": num(r.get("import_consumption")), "reading": num(r.get("import_reading")),
                     "export_kwh": num(r.get("export_consumption")), "amount": num(r.get("amount"))})
    return sorted(rows, key=lambda r: r["day"])


def load_profile(raw, day):
    """getLoadProfile -> [{"time": "HH:MM", "ts", "kwh", "kw", "pf"}] for one day, oldest first. The portal labels
    each 15-minute block with its end time (the newest block matches the meter's own time)."""
    out = []
    for b in (raw or {}).get("loadProfileList") or []:
        t = str(b.get("timeBlock") or "")
        if not re.fullmatch(r"\d\d:\d\d", t):
            continue
        try:
            ts = datetime.strptime(f"{day} {t}", "%Y-%m-%d %H:%M").timestamp()
        except ValueError:
            continue
        row = {"time": t, "ts": ts, "kwh": num(b.get("blockConsumptionKWH")), "kw": num(b.get("blockDemondKW")),
               "pf": num(b.get("systemPF"))}
        for k in ("kwh", "kw", "pf"):
            if not isinstance(row[k], float):
                row[k] = None
        out.append(row)
    return sorted({r["ts"]: r for r in out}.values(), key=lambda r: r["ts"])


def _columns(block, key_len):
    """The portal's column layout {"date": [...], "kwh": [...], ...} -> rows, one per date."""
    dates = (block or {}).get("date") or []
    rows = []
    for i, d in enumerate(dates):
        d = str(d)[:key_len]
        get = lambda k: num(((block.get(k) or [])[i:i + 1] or [None])[0])
        row = {"date": d, "kwh": get("kwh"), "kvah": get("kvah"), "kw": get("kw"), "kva": get("kva"),
               "sanction_kw": get("sanctionLoad")}
        for k in ("kwh", "kvah", "kw", "kva", "sanction_kw"):
            if not isinstance(row[k], float):
                row[k] = None
        rows.append(row)
    return rows


def days(raw):
    """getDayWiseUsageAnalysis -> [{"day", "kwh", "kvah", "kw" (the day's peak demand), "kva", "sanction_kw"}], oldest
    first, from both periods it sends ("today" and "previouse")."""
    rows = {}
    for key in ("previouse", "previous", "today"):
        for r in _columns((raw or {}).get(key), 10):
            d = r.pop("date")
            if re.fullmatch(r"\d{4}-\d\d-\d\d", d):
                rows[d] = {"day": d, **r}
    return [rows[d] for d in sorted(rows)]


def months(raw):
    """getMonthWiseUsageAnalysis -> [{"month": "YYYY-MM", "kwh", "kvah", "kw" (the month's peak demand), "kva",
    "sanction_kw"}], oldest first, from both years."""
    rows = {}
    for key in ("previousYear", "currentYear"):
        for r in _columns((raw or {}).get(key), 7):
            d = r.pop("date")
            if re.fullmatch(r"\d{4}-\d\d", d):
                rows[d] = {"month": d, **r}
    return [rows[m] for m in sorted(rows)]


def bill(raw):
    """getPredictiveBill -> {"amount" (rupees), "kwh"} for this month, or None."""
    if (raw or {}).get("status") != "Success":
        return None
    amount, kwh = num(raw.get("predictiveBillAmount")), num(raw.get("estimatedEnergyConsumption"))
    if not isinstance(amount, float) and not isinstance(kwh, float):
        return None
    return {"amount": amount if isinstance(amount, float) else None, "kwh": kwh if isinstance(kwh, float) else None}


INFO_KEYS = ("kno", "customerName", "mtrno", "mtrmake", "phase", "meterType", "tariffType", "meterStatus",
             "netMeterStatus", "balance", "estimatedBill")


class Client:
    def __init__(self, mobile, password, timeout=30, session=None):
        if not mobile or not password:
            raise AuthError("the HPSEBL mobile number and password are not set")
        self.mobile, self.password, self.timeout = mobile, password, timeout
        self.session = session or requests.Session()
        self.lock = threading.Lock()
        self.logged_in = False
        self.portals = {}   # connection id -> {"url", "bearer", "exp", "kno", "info"}

    # --------------------------------------------------------- ios.hpseb.in
    def _ios(self, name, accept, data=None):
        headers = {"User-Agent": APP_UA, "Accept": accept}
        r = None
        for _ in range(2):
            r = self.session.request("POST", f"{IOS_BASE}/{name}", data=data, headers=headers,
                                     timeout=self.timeout, allow_redirects=False)
            # The first call after a login is sometimes answered with a 302 to index.php and a new cookie;
            # the app repeats the call, and so do we.
            if r.status_code != 302:
                break
        if r.status_code == 302:
            self.logged_in = False
            raise AuthError(f"{name}: the session was refused")
        r.raise_for_status()
        return r

    def login(self):
        self.session.cookies.clear()
        self.logged_in = False
        self.portals.clear()
        state = self._ios("vc.php", ACCEPT_TEXT, {"appVersion": APP_VERSION}).text.strip()
        if state != "VALID":
            raise AuthError(f"HPSEBL no longer accepts app version {APP_VERSION} ({state[:40]!r})")
        r = self._ios("login.php", ACCEPT_TEXT, {"email": self.mobile, "password": self.password})
        if not r.text.strip().startswith("Login Successfully"):
            raise AuthError("HPSEBL refused the login: wrong mobile number or password?")
        self.logged_in = True

    def connections(self):
        """[(connection id, label)] on the account."""
        with self.lock:
            if not self.logged_in:
                self.login()
            return parse_connections(self._ios("coninfo.php", ACCEPT_HTML).text)

    # --------------------------------------------------------- Apraava portal
    def _post(self, url, path, body, bearer=None):
        """POST to the portal's API. `url` is the portal page's origin (sent as Origin, like the page does)."""
        headers = {"User-Agent": WEB_UA, "Accept": "*/*", "Content-Type": "application/json",
                   "Origin": url, "Referer": url + "/"}
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"
        r = self.session.request("POST", api_base(url) + path, json=body, headers=headers, timeout=self.timeout)
        if r.status_code in (401, 403):
            raise AuthError(f"the meter portal refused the token (HTTP {r.status_code})")
        r.raise_for_status()
        return r.json()

    def _open(self, cid):
        """A fresh portal token for one connection. Logs in first if needed (once more if the session died)."""
        for attempt in range(2):
            if not self.logged_in:
                self.login()
            try:
                entry = self._ios("smart-meter-entry.php", ACCEPT_JSON, {"loginID": cid, "userMob": self.mobile}).json()
                if not entry.get("status"):
                    raise entry_refusal(entry.get("msg"))
                tok = self._ios("jwt-token.php", ACCEPT_JSON, {"conid": cid}).json()
                break
            except NoMeter:
                raise
            except AuthError:
                if attempt:
                    raise
                self.logged_in = False
        tokens = [t.get("token") for t in tok.get("tokens") or [] if t.get("token")]
        if not tokens:
            raise NoMeter("no smart meter for this connection (no portal token)")
        url = str(tok.get("durl") or DEFAULT_PORTAL).rstrip("/")
        if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d{1,5})?", url):
            raise AuthError("HPSEBL sent an unexpected portal address")
        dash = self._post(url, DASHBOARD_PATH, {"token": tokens[0]})
        if not dash.get("kno"):
            raise NoMeter("the meter portal has no meter for this connection")
        bearer = dash.get("jwtToken") or tokens[0]
        p = {"url": url, "bearer": bearer, "kno": str(dash["kno"]),
             "exp": jwt_expiry(bearer) or time.time() + TOKEN_FALLBACK_S,
             "info": {k: dash.get(k) for k in INFO_KEYS}}
        self.portals[cid] = p
        return p

    def _call(self, cid, path, extra=None):
        """POST {"kno": ..., **extra} with the connection's token; a refused token is renewed once (the portal keeps
        one token per connection, so the HPSEBL app on a phone can take it away at any time)."""
        with self.lock:
            p = self.portals.get(cid)
            if not p or time.time() > p["exp"] - TOKEN_MARGIN_S:
                p = self._open(cid)
            extra = extra(p) if callable(extra) else (extra or {})
            try:
                return self._post(p["url"], path, {"kno": p["kno"], **extra}, p["bearer"])
            except AuthError:
                p = self._open(cid)
                return self._post(p["url"], path, {"kno": p["kno"], **extra}, p["bearer"])

    def live(self, cid):
        return reading(self._call(cid, LIVE_PATH))

    def week(self, cid):
        return week(self._call(cid, WEEK_PATH))

    def load_profile(self, cid, day):
        """The 15-minute blocks of one day ("YYYY-MM-DD")."""
        return load_profile(self._call(cid, PROFILE_PATH, {"date": day}), day)

    def days(self, cid):
        return days(self._call(cid, DAYS_PATH))

    def months(self, cid):
        return months(self._call(cid, MONTHS_PATH))

    def bill(self, cid):
        return bill(self._call(cid, BILL_PATH, lambda p: {"mtrno": (p.get("info") or {}).get("mtrno") or ""}))

    def info(self, cid):
        """The meter's details from the portal (customer name, meter number, make, tariff ...)."""
        with self.lock:
            p = self.portals.get(cid)
            if not p or time.time() > p["exp"] - TOKEN_MARGIN_S:
                p = self._open(cid)
            return dict(p["info"])


def check_login(mobile, password, timeout=20):
    """For the Settings preview: logs in once and lists the account's connections. Raises AuthError."""
    c = Client(mobile, password, timeout)
    try:
        return c.connections()
    except requests.RequestException as ex:
        raise AuthError(f"can't reach HPSEBL ({type(ex).__name__})") from None
