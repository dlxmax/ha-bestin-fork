"""Offline test: Smart Home 2.0 login with an ID and password.

Wallpads without a mobile device registration menu (such as a 2009 wallpad)
can't register a UUID. The official app (com.mobiletalk.valley 1.5.4) has a
second login for them ("v20plus"): sign up in the app, get approved, then
log in with an ID and password. Old iPark app accounts already work on some
complexes (checked 2026-12-11).

  1. The 2.0 menu offers ID login first, then register, then "I have a UUID".
  2. Like the app, the complex is picked by region first. Regions are sorted
     and show how many complexes they hold; test complexes are hidden.
  3. The complex dropdown shows only that region, sorted by name.
  4. Login posts {url, type: basic, base64} to {complex}/v2/api/token with
     "Authorization: basic base64(id:password)", both trimmed as in the app.
  5. A refused login shows the server's message (err.msg).
  6b. The form asks only for complex, ID and password: no elevator count,
      wallpad IP or elevator checkbox.
  6. Success creates an entry with the token, the complex URL, the ID and
     password under v2_account_* keys (no "username", which would make the
     hub treat it as Smart Home 1.0), titled with the complex and unit.
  7. http:// complex URLs are sent over https (http doesn't answer, and the
     password must not go out in plain text).
  8. No complex list: the server address is typed in.
  9. The session refresh in center.py uses the ID login, not /v3/auth/login,
     and runs every 50 minutes (tokens last 60).
 10. Strings exist in en.json and ko.json; diagnostics redact the new keys.
 11. The register path also asks for the region first.
 12. Like the app's home screen, refs/site "additional" decides the extras:
     "elevator" adds the down/up call switches (no IP needed), "onepass"
     adds one switch per lobby door, named as the lobby phone shows it.
     A complex without them gets neither.
 13. Opening a door posts {appname: "스마트홈2.0", alias} to
     /v2/api/onepass/doors/{id}/apply, as the app does; turning the switch
     off sends nothing. Elevator calls use only the app path.
 14. The old iPark app option is labelled "(old)" and listed last; the
     Smart Home integration comes first.
 15. Per-room thermostats ("division" in the feature list): each room
     is read as thermostat/1?unit=roomN, as the app does (plain thermostat/1
     says result:fail). A row whose setpoint is outside the app's 5-40 range
     (such as a room 6 pinned at 63) is not a thermostat. Setting a room sends
     {"unit": "roomN", "state": "on/24"} to thermostat/1, then rereads it.
     Setpoints are whole degrees (one complex answers 23.5 with result:fail) unless
     the feature's "option" gives another step, as the app reads it.
 16. The server labels JSON as text/plain; it is read anyway.
 17. Devices found before their platform is ready are still handed to it
     (the lights and doorlock were missing on the first real setup).

Uses the real aiohttp against a local server standing in for the complex
server. Run with: uv run --with aiohttp python tests/test_v2_account.py
"""

import asyncio
import base64
import json
from datetime import timedelta
import importlib.util
import logging
import os
import sys
import types

from aiohttp import ClientSession, web

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.join(ROOT, "custom_components", "bestin")

# The key in the app bundle (main.59b46280de06d4c9.js, xApiKey()).
APP_KEY = (
    "ZXlKaGJHY2lPaUpJVXpJMU5pSXNJblI1Y0NJNklrcFhWQ0o5LmV5SnpaV055WlhRaU9pSXhNak0w"
    "TlRZM09Ea3dJaXdpYm1GdFpTSTZJbk50WVhKMGFHOXRaU0o5Ljk5YjBNYWtXUkNaSzhhVExkOW1X"
    "OFlXanR5VnNpd2k5NmNlWjNkYzZzWFk"
)


class _Permissive:
    def __getattr__(self, name):
        return _Permissive()

    def __call__(self, *a, **kw):
        return _Permissive()

    def __iter__(self):
        return iter(())


class _Base:
    """Stands in for Home Assistant's ConfigFlow; records what each step shows."""

    def __init_subclass__(cls, **kwargs):
        pass

    def async_show_form(self, **kw):
        return {"type": "form", **kw}

    def async_show_menu(self, **kw):
        return {"type": "menu", **kw}

    def async_create_entry(self, **kw):
        return {"type": "create_entry", **kw}

    async def async_set_unique_id(self, uid):
        self.unique_id = uid

    def _abort_if_unique_id_configured(self):
        pass


def _fake(name, **attrs):
    mod = types.ModuleType(name)
    mod.__getattr__ = lambda attr: _Permissive()
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


UNDEFINED = object()
_fake(
    "voluptuous",
    UNDEFINED=UNDEFINED,
    Schema=lambda d: d,
    Required=lambda key, default=UNDEFINED: ("required", key, default),
    # 목록 기본값 (여러 개 고르기) 은 튜플로 / A list default (multi-select) as a tuple.
    Optional=lambda key, default=UNDEFINED, description=None: (
        "optional", key, tuple(default) if isinstance(default, list) else default
    ),
)
for _name in (
    "xmltodict",
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.climate",
    "homeassistant.components.climate.const",
    "homeassistant.components.light",
    "homeassistant.core",
    "homeassistant.helpers",
    "homeassistant.helpers.event",
    "homeassistant.helpers.entity_registry",
    "homeassistant.helpers.aiohttp_client",
    "homeassistant.loader",
):
    _fake(_name)
_fake("homeassistant.helpers.config_validation", string=str)
_fake("homeassistant.helpers.selector", selector=lambda cfg: ("selector", cfg))
sys.modules["homeassistant"].helpers = sys.modules["homeassistant.helpers"]
sys.modules["homeassistant.helpers"].config_validation = sys.modules[
    "homeassistant.helpers.config_validation"]
_fake("homeassistant.config_entries", ConfigFlow=_Base, OptionsFlow=_Base)
class _Platform:
    """Platform.SWITCH.value == "switch", as in Home Assistant."""

    def __getattr__(self, name):
        return types.SimpleNamespace(value=name.lower())


_fake("homeassistant.const", Platform=_Platform())
ha_const = sys.modules["homeassistant.const"]
for _key in ("CONF_IP_ADDRESS", "CONF_USERNAME", "CONF_PASSWORD", "CONF_UUID",
             "CONF_SCAN_INTERVAL", "CONF_URL", "CONF_PORT", "CONF_TYPE"):
    setattr(ha_const, _key, _key.lower().removeprefix("conf_"))
sys.modules["homeassistant.core"].callback = lambda func: func

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
for _name in ("bst.controller", "bst.until", "bst.hub", "bst.iparkapp",
              "bst.report", "bst.iparkapp_const", "bst.diagnostics"):
    _fake(_name)
# center.py 가 쓰는 읽기 간격 / Read timings center.py uses.
for _key, _val in (("THERMOSTAT_POLL_SECONDS", 300), ("THERMOSTAT_IDLE_POLL_SECONDS", 1800),
                   ("ENERGY_POLL_MINUTE", 10), ("DEFAULT_V2_SCAN_INTERVAL", 60),
                   ("CONF_FREQUENT_READS", "frequent_reads"),
                   ("CONF_FREQUENT_MINUTES", "frequent_minutes"),
                   ("DEFAULT_FREQUENT_MINUTES", 5), ("FREQUENT_MINUTES_RANGE", (5, 60))):
    setattr(sys.modules["bst.iparkapp_const"], _key, _val)


def _load(modname, filename):
    spec = importlib.util.spec_from_file_location(modname, f"{REPO}/{filename}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[modname] = mod
    spec.loader.exec_module(mod)
    return mod


const = _load("bst.const", "const.py")
center = _load("bst.center", "center.py")
config_flow = _load("bst.config_flow", "config_flow.py")

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got {got!r}, want {want!r}")
    if not ok:
        failures.append(name)


def field(schema, key):
    for marker, validator in schema.items():
        if marker[1] == key:
            return marker, validator
    raise KeyError(key)


v2_account = sys.modules["bst.v2_account"]

# --- 7. https ---------------------------------------------------------------
check("http becomes https", v2_account.v2_account_base_url("http://abc.labs-smart.com/"),
      "https://abc.labs-smart.com")
check("https kept", v2_account.v2_account_base_url(" https://a.hdc-smart.com "),
      "https://a.hdc-smart.com")
check("bare host gets https", v2_account.v2_account_base_url("a.hdc-smart.com"),
      "https://a.hdc-smart.com")



class _Reply:
    def __init__(self, status, text):
        self.status, self._text = status, text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def text(self, errors="strict"):
        return self._text


class _Post:
    def __init__(self, status, text):
        self.reply = _Reply(status, text)

    def post(self, *a, **kw):
        return self.reply


async def _login_with(status, text):
    return await v2_account.v2_account_login(_Post(status, text), "a.hdc-smart.com", "id", "pw")


check("a non-JSON refusal carries the server's text",
      asyncio.run(_login_with(502, "<html>\n<h1>502 Bad Gateway</h1>\n</html>")),
      (None, ("login_failed", "HTTP 502: <html> <h1>502 Bad Gateway</h1> </html>")))
check("an empty refusal is just the status",
      asyncio.run(_login_with(503, "")), (None, ("login_failed", "HTTP 503")))
check("the server's err is passed through",
      asyncio.run(_login_with(500, '{"err": {"msg": "Unauthorized"}}')),
      (None, ("login_failed", {"msg": "Unauthorized"})))

ID, PW = "dlxtest", "pa:ss 한"
tokens: list[dict] = []
legacy_logins: list[str] = []
state = {"valley_down": False}


async def token(request):
    body = await request.json()
    tokens.append({"headers": dict(request.headers), "json": body})
    want = "basic " + base64.b64encode(f"{ID}:{PW}".encode()).decode()
    if request.headers.get("Authorization") != want:
        return web.json_response({"err": {"msg": "Unauthorized"}}, status=500)
    return web.json_response({"access-token": f"TOK{len(tokens)}", "alias": ID,
                              "expired-min": 60, "identifier": "101/1203",
                              "site": "31990001", "site_name": "예시1차"})


async def legacy_login(request):
    legacy_logins.append(request.path)
    return web.json_response({"access-token": "WRONG", "url": "x"})


async def valley(request):
    if state["valley_down"]:
        return web.Response(status=401)
    return web.json_response(COMPLEXES)


COMPLEXES: list[dict] = []
site_calls: list[tuple] = []
DOORS = [
    {"dong_code": "101", "id": 806, "lobby_id": "21", "lobby_name": "101동 지하1층 21번"},
    {"dong_code": "101", "id": 805, "lobby_id": "20", "lobby_name": "101동 지상1층 20번"},
    {"dong_code": "101", "id": 807, "lobby_id": "22", "lobby_name": "101동 지하2층 22번"},
]


async def complex_api(request):
    body = await request.text()
    try:
        body = json.loads(body) if body else None
    except ValueError:
        pass
    site_calls.append((request.method, request.path, body, request.headers.get("access-token")))
    path = request.path
    if path == "/v2/api/refs/site" and state.get("site_down"):
        return web.Response(status=404)
    if path == "/v2/api/onepass/doors" and state.get("doors_down"):
        return web.Response(status=500)
    if path == "/v2/api/refs/site":
        extra = [{"category": c, "endpoint": "x", "method": "GET"} for c in state["site"]]
        # The server sends "additional" as a JSON string.
        return web.json_response({"site_code": "31990001", "additional": json.dumps(extra)})
    if path == "/v2/api/onepass/doors":
        return web.json_response(DOORS + state.get("doors_extra", []))
    if path == "/v2/api/features/apply":
        return web.Response(text=json.dumps({"result": "ok", "features": state.get("features", [])}),
                            content_type="text/plain")
    if path == "/v2/api/features/thermostat/1/apply" and request.method == "GET":
        unit = request.query.get("unit")
        rooms = {"room1": "on/23/22", "room2": "off/19/21", "room3": "on/63/63"}
        if unit not in rooms:
            return web.json_response({"result": "fail", "units": [{"unit": "null", "state": ""}]})
        return web.Response(text=json.dumps({"result": "ok", "units": [{"unit": unit, "state": rooms[unit]}]}),
                            content_type="text/plain")
    if path == "/v2/api/features/livinglight/1/apply" and request.method == "GET":
        return web.json_response({"result": "ok", "units": [
            {"unit": "switch1", "state": "on"}, {"unit": "switch2", "state": "off"}]})
    return web.json_response({"result": "ok"})


async def main():
    app = web.Application()
    app.router.add_post("/v2/api/token", token)
    app.router.add_post("/v3/auth/login", legacy_login)
    app.router.add_get("/v3/auth/valley", valley)
    app.router.add_route("*", "/v2/api/{tail:.*}", complex_api)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    base = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"

    COMPLEXES[:] = [
        {"address": "서울 중구 예시로 1", "code": "31990001", "location": "경기도",
         "name": "예시아이파크1차", "url": base + "/", "vendor": "아이파크"},
        {"address": "경기 구리시", "code": "31080002", "location": "경기도",
         "name": "구리갈매역", "url": "https://igmy.hdc-smart.com", "vendor": "아이파크"},
        {"address": "서울", "code": "11000001", "location": "서울시",
         "name": "가나다", "url": "https://x.hdc-smart.com", "vendor": "대외"},
        {"address": "서울", "code": "T1", "location": "서울시",
         "name": "단지1", "url": "https://valley.luxians.com", "vendor": "시험용"},
        {"address": "", "code": "T2", "location": "테스트",
         "name": "테스트단지-LABS", "url": "https://dev.hdc-smart.com", "vendor": "아이파크"},
    ]

    # The local server is plain http; keep it as is for the test.
    plain = lambda u: u.strip().rstrip("/")
    v2_account.v2_account_base_url = plain
    config_flow.v2_account_base_url = plain
    config_flow.V2_VALLEY_URL = base + "/v3/auth/valley"
    center.V2_LOGIN_URL = base + "/v3/auth/login"

    sessions = []

    def make_session(hass):
        s = ClientSession()
        sessions.append(s)
        return s

    config_flow.async_create_clientsession = make_session
    flow_cls = next(
        v for v in vars(config_flow).values()
        if isinstance(v, type) and hasattr(v, "async_step_center_v2_account")
    )

    def new_flow():
        f = object.__new__(flow_cls)
        f.hass = None
        return f

    # --- 1. menus -----------------------------------------------------------
    flow = new_flow()
    res = await flow.async_step_user()
    check("Smart Home integration listed first", res["menu_options"],
          ["center", "unite3", "local", "iparkapp"])
    res = await flow.async_step_center({"version": const.CONF_VERSION_2})
    check("2.0 menu order", res["menu_options"],
          ["center_v2_account", "center_v2_register", "center_v2"])

    # --- 2. region ------------------------------------------------------------
    res = await flow.async_step_center_v2_account()
    check("region first", (res["type"], res["step_id"]), ("form", "center_v2_region"))
    _, sel = field(res["data_schema"], "region")
    check("regions sorted with counts, test complexes hidden",
          sel[1]["select"]["options"],
          [{"value": "경기도", "label": "경기도 (2)"}, {"value": "서울시", "label": "서울시 (1)"}])

    # --- 3. complexes in the region -----------------------------------------------
    res = await flow.async_step_center_v2_region({"region": "경기도"})
    check("then the ID form", (res["type"], res["step_id"]), ("form", "center_v2_account"))
    _, sel = field(res["data_schema"], "site")
    check("only that region, by name", [o["value"] for o in sel[1]["select"]["options"]],
          ["31080002", "31990001"])
    check("ID form fields", [m[1] for m in res["data_schema"]],
          ["site", "username", "password"])

    # --- 5. refused -----------------------------------------------------------------
    res = await flow.async_step_center_v2_account(
        {"site": "31990001", "username": ID, "password": "nope"})
    check("refused stays", res["step_id"], "center_v2_account")
    check("refused error", res["errors"], {"base": "login_failed"})
    check("refused shows the server message", res["description_placeholders"]["err"],
          "Unauthorized")

    # --- 4/6. success ------------------------------------------------------------------
    res = await flow.async_step_center_v2_account(
        {"site": "31990001", "username": f" {ID} ", "password": f"{PW} "})
    sent = tokens[-1]
    cred = base64.b64encode(f"{ID}:{PW}".encode()).decode()
    check("basic auth, trimmed", sent["headers"].get("Authorization"), "basic " + cred)
    check("token body as in the app", sent["json"], {"url": base, "type": "basic", "base64": cred})
    check("browser UA", sent["headers"].get("User-Agent"), const.V2_USER_AGENT)
    check("entry created", res["type"], "create_entry")
    check("title", res["title"], "예시1차 101/1203")
    data = res["data"]
    check("entry keys", sorted(data), ["session", "v2_account_id",
                                       "v2_account_password", "v2_account_url"])
    check("stored ID and password trimmed", (data["v2_account_id"], data["v2_account_password"]),
          (ID, PW))
    check("session has the complex URL", data["session"]["url"], base)
    check("session token", data["session"]["access-token"], f"TOK{len(tokens)}")
    check("unique id", flow.unique_id, f"v2account:31990001:101/1203:{ID}")

    # --- 8. no list --------------------------------------------------------------------
    state["valley_down"] = True
    flow = new_flow()
    res = await flow.async_step_center_v2_account()
    check("no list: straight to the form", res["step_id"], "center_v2_account")
    check("no list: server address field", field(res["data_schema"], "server")[1], str)
    res = await flow.async_step_center_v2_account(
        {"server": base, "username": ID, "password": PW})
    check("no list: login works", res["type"], "create_entry")
    state["valley_down"] = False

    # --- 11. register asks for the region too ------------------------------------------
    flow = new_flow()
    res = await flow.async_step_center_v2_register()
    check("register: region first", res["step_id"], "center_v2_region")
    res = await flow.async_step_center_v2_region({"region": "서울시"})
    check("register: then its form", res["step_id"], "center_v2_register")
    _, sel = field(res["data_schema"], "site")
    check("register: region's complexes", [o["value"] for o in sel[1]["select"]["options"]],
          ["11000001"])

    # --- 9. center.py refresh ------------------------------------------------------------
    stored = {}

    class Entries:
        def async_update_entry(self, entry, data):
            stored.update(data)
            entry.data = data

    class Hass:
        config_entries = Entries()
        loop = property(lambda self: asyncio.get_running_loop())

        def create_task(self, coro):
            coro.close()

    class Entry:
        data = {"v2_account_url": base, "v2_account_id": ID, "v2_account_password": PW,
                "session": {"access-token": "OLD", "url": base}}
        options = {}

    intervals = []
    center.async_track_time_interval = lambda hass, fn, iv: intervals.append(iv) or (lambda: None)
    api = center.BestinCenterAPI(Hass(), Entry(), {}, "hub", "Smart Home 2.0", lambda *a: None)
    n = len(tokens)
    await api.start()
    check("refresh used the ID login", len(tokens), n + 1)
    check("refresh did not use /v3/auth/login", legacy_logins, [])
    check("refreshed token stored", stored["session"]["access-token"], f"TOK{n + 1}")
    check("refreshed session keeps the URL", stored["session"]["url"], base)
    check("refresh every 50 min", intervals[0], timedelta(minutes=50))
    await api.stop()

    # --- 12/13. complex features, lobby doors, elevator ---------------------------
    async def run_status(site_features):
        state["site"] = site_features
        added = []
        api = center.BestinCenterAPI(Hass(), Entry(), {}, "hub", "Smart Home 2.0",
                                     lambda signal, dev: added.append(dev.info.device_id))
        api.entry.data = {**Entry.data, "session": {"access-token": "T", "url": base,
                                                    "alias": "dlxmax"}}
        await api._v2_device_status()
        return api, added

    api, added = await run_status(["onepass", "elevator"])
    check("features read", sorted(api.site_categories), ["elevator", "onepass"])
    check("switches added", sorted(added), sorted([
        "bestin_lobby_805", "bestin_lobby_806", "bestin_lobby_807",
        "bestin_elevator_1_1", "bestin_elevator_1_up"]))
    check("no floor/direction sensors without an IP",
          [a for a in added if "floor" in a or "direction" in a], [])
    check("door names in lobby_id order", list(api.lobby_doors.values()),
          ["101동 지상1층 20번", "101동 지하1층 21번", "101동 지하2층 22번"])
    n = len(site_calls)
    await api._v2_device_status()
    check("features read once", [c for c in site_calls[n:] if c[1] == "/v2/api/refs/site"], [])

    await api.enqueue_command("bestin_lobby_806", None, switch="on")
    check("door open request", site_calls[-1],
          ("POST", "/v2/api/onepass/doors/806/apply", {"appname": "스마트홈2.0", "alias": "dlxmax"}, "T"))
    n = len(site_calls)
    await api.enqueue_command("bestin_lobby_806", None, switch="off")
    check("turning a door off sends nothing", site_calls[n:], [])

    await api.enqueue_command("bestin_elevator_1_up", None, switch="on")
    await asyncio.sleep(0)
    check("elevator up call, app path only", site_calls[-1][:2], ("POST", "/v2/api/elevator/up"))
    check("no admin path without a UUID",
          [c for c in site_calls if c[1].startswith("/v2/admin")], [])
    await api.stop()

    api, added = await run_status([])
    check("plain complex: no extras", added, [])
    await api.stop()

    # --- 13b. lobby doors fail: elevator doesn't wait; odd door ids skipped ----------
    state["doors_down"] = True
    api, added = await run_status(["onepass", "elevator"])
    check("doors down: elevator still added", sorted(a for a in added if "elevator" in a),
          ["bestin_elevator_1_1", "bestin_elevator_1_up"])
    check("doors down: features kept", sorted(api.site_categories), ["elevator", "onepass"])
    check("doors down: no doors yet", [a for a in added if "lobby" in a], [])
    state["doors_down"] = False
    state["doors_extra"] = [{"id": "A1", "lobby_id": "9", "lobby_name": "odd"}]
    n = len(site_calls)
    await api._v2_device_status()
    check("doors read on the next pass", sorted(a for a in added if "lobby" in a),
          ["bestin_lobby_805", "bestin_lobby_806", "bestin_lobby_807"])
    check("site features not read again", [c for c in site_calls[n:] if c[1] == "/v2/api/refs/site"], [])
    n = len(site_calls)
    await api._v2_device_status()
    check("doors read once", [c for c in site_calls[n:] if c[1] == "/v2/api/onepass/doors"], [])
    state.pop("doors_extra")
    await api.stop()

    # --- 13c. refs/site failing warns once until it recovers -------------------------
    warns = []
    orig_warning = center.LOGGER.warning
    center.LOGGER.warning = lambda msg, *a, **k: warns.append(str(msg))
    state["site_down"] = True
    api, added = await run_status(["elevator"])
    await api._v2_device_status()
    await api._v2_device_status()
    check("site down: one warning for three reads",
          len([w for w in warns if "complex's features" in w]), 1)
    state["site_down"] = False
    await api._v2_device_status()
    check("site back: features read", sorted(api.site_categories), ["elevator"])
    center.LOGGER.warning = orig_warning
    await api.stop()

    # --- 13d. a failed token refresh is retried soon ---------------------------------
    delays = []
    orig_call_later = center.async_call_later
    center.async_call_later = lambda hass, delay, fn: delays.append(delay) or (lambda: None)
    api = center.BestinCenterAPI(Hass(), Entry(), {}, "hub", "Smart Home 2.0", lambda *a: None)
    api.entry.data = {**Entry.data, "v2_account_password": "wrong"}
    await api._v2_account_refresh_session()
    check("refresh failed: retry in 60 s", delays, [60])
    api.feature_status_retry.pop("session")  # the retry fires
    await api._v2_account_refresh_session()
    check("failed again: then every 5 min", delays, [60, 300])
    api.feature_status_retry.pop("session")
    api.entry.data = dict(Entry.data)
    await api._v2_account_refresh_session()
    check("recovered: no more retries", (delays, api.session_refresh_failures), ([60, 300], 0))
    center.async_call_later = orig_call_later
    await api.stop()

    # --- 13e. thermostat step: 0.5 kept for complexes without option or division -----
    state["features"] = [{"name": "thermostat", "quantity": 1}]
    api, added = await run_status([])
    check("no option, no division: default step", api.thermostat_step, None)
    await api.stop()

    # --- 15/16. per-room thermostats, text/plain JSON ------------------------------
    state["features"] = [{"name": "thermostat", "quantity": 1, "division": 3},
                         {"name": "livinglight", "quantity": 1}]
    n = len(site_calls)
    api, added = await run_status([])
    reads = [c for c in site_calls[n:] if c[1].startswith("/v2/api/features/thermostat")]
    check("rooms read through thermostat/1", {c[1] for c in reads},
          {"/v2/api/features/thermostat/1/apply"})
    check("thermostats: rooms 1-2, not the 63 row", sorted(a for a in added if "thermostat" in a),
          ["bestin_thermostat_1", "bestin_thermostat_2"])
    # HA's key constants are stubs here, so compare the readings by value.
    check("room 1 setpoint and current",
          [v for v in api.devices["bestin_thermostat_1"].info.state.values() if isinstance(v, float)],
          [23.0, 22.0])
    check("lights from a text/plain feature list", sorted(a for a in added if "light" in a),
          ["bestin_livinglight_1_1", "bestin_livinglight_1_2"])
    n = len(site_calls)
    check("whole degrees without an option", api.thermostat_step, 1.0)
    await api.enqueue_command("bestin_thermostat_2", None, room="on/23.5/21.0")
    check("room command as in the app, rounded half up", site_calls[n],
          ("PUT", "/v2/api/features/thermostat/1/apply", {"unit": "room2", "state": "on/24"}, "T"))
    await api.enqueue_command("bestin_thermostat_2", None, room="on/22.5/21.0")
    check("22.5 rounds up too", [c for c in site_calls if c[0] == "PUT"][-1][2],
          {"unit": "room2", "state": "on/23"})
    api.thermostat_step = 0.5  # a complex whose option says 0.5
    await api.enqueue_command("bestin_thermostat_2", None, room="on/23.5/21.0")
    check("half degrees when the option allows", [c for c in site_calls if c[0] == "PUT"][-1][2],
          {"unit": "room2", "state": "on/23.5"})
    api.thermostat_step = 1.0
    check("then rereads that room", site_calls[n + 1][:2], ("GET", "/v2/api/features/thermostat/1/apply"))
    await api.enqueue_command("bestin_thermostat_1", None, room="off/23.0")
    check("off keeps a whole number", site_calls[-2][2], {"unit": "room1", "state": "off/23"})
    n = len(site_calls)
    await api.request_feature_command("thermostat", 2, "room2", "on/None")
    check("no setpoint yet: nothing sent, no crash", [c for c in site_calls[n:] if c[0] == "PUT"], [])
    state["features"] = []

    # --- 17. devices found before the platform is ready ------------------------------
    check("platform setup gets earlier devices",
          sorted(d.info.device_id for d in api.get_devices_from_domain("climate")),
          ["bestin_thermostat_1", "bestin_thermostat_2"])
    await api.stop()

    for s in sessions:
        await s.close()
    await runner.cleanup()


logging.disable(logging.CRITICAL)
asyncio.run(main())

# --- 10. strings and redaction -------------------------------------------------------
for lang in ("en", "ko"):
    cfg = json.load(open(f"{REPO}/translations/{lang}.json", encoding="utf-8"))["config"]
    steps = cfg["step"]
    check(f"{lang}: account menu entry", "center_v2_account" in steps["center_v2_start"]["menu_options"], True)
    check(f"{lang}: account fields", sorted(steps["center_v2_account"]["data"]),
          ["password", "server", "site", "username"])
    check(f"{lang}: account shows errors", "{report}" in steps["center_v2_account"]["description"], True)
    check(f"{lang}: region field", list(steps["center_v2_region"]["data"]), ["region"])
    text = json.dumps([steps[k] for k in ("center_v2_start", "center_v2_account", "center_v2_region")],
                      ensure_ascii=False)
    check(f"{lang}: no em dash", "\u2014" in text, False)
for lang, label in (("en", "iPark Smarthome App (old)"),
                    ("ko", "iPark 스마트홈 앱 (예전) / iPark Smarthome App (old)")):
    cfg = json.load(open(f"{REPO}/translations/{lang}.json", encoding="utf-8"))["config"]
    check(f"{lang}: old app labelled", cfg["step"]["user"]["menu_options"]["iparkapp"], label)
report_src = open(f"{REPO}/report.py", encoding="utf-8").read()
for key in ("v2_account_id", "v2_account_password", "v2_account_url"):
    check(f"diagnostics redact {key}", f'"{key}"' in report_src, True)

# --- options: pulse order lives on the heating device page, not the form ----
import types as _types
_cf = config_flow
for label, data in (
    ("RS-485", {}),
    ("1.0", {_cf.CONF_SESSION: {}, _cf.CONF_USERNAME: "u"}),
    ("2.0", {_cf.CONF_SESSION: {}}),
    ("3.0", {_cf.CONF_UNITE3: {}}),
    ("iPark app", {_cf.CONF_IPARKAPP_SITE: "s"}),
):
    handler = _cf.OptionsFlowHandler.__new__(_cf.OptionsFlowHandler)
    handler.entry = _types.SimpleNamespace(data=data, options={})
    keys = [m[1] for m in handler.get_data_schema()]
    check(f"options: {label} has no pulse order field", "duty_pulse_order" in keys, False)
    # 예전 iPark 앱은 초, 나머지는 분 / Seconds on the old iPark app, else minutes.
    units = [v[1]["number"]["unit_of_measurement"]
             for m, v in handler.get_data_schema().items() if m[1] == "scan_interval"]
    check(f"options: {label} scan interval unit", units,
          {"RS-485": [], "iPark app": ["s"]}.get(label, ["min"]))

# 설정 화면을 저장해도 기기 페이지에서 저장한 값은 남아요 / Saving the
# settings screen keeps the values saved from the device page.
# 진짜 목록으로 / With the real list.
_cf.ROOM_SETTING_PREFIXES = _load("bst.real_iparkapp_const", "iparkapp_const.py").ROOM_SETTING_PREFIXES
handler = _cf.OptionsFlowHandler.__new__(_cf.OptionsFlowHandler)
handler.entry = _types.SimpleNamespace(data={_cf.CONF_SESSION: {}}, options={
    "duty_pulse_order": "5,3,4,2,1", "valve_open_minutes_1": 3.5,
    "room_temp_sensor_1": "sensor.x", "scan_interval": 60,
})
saved = asyncio.run(handler.async_step_settings({"scan_interval": 30.0}))["data"]
check("settings save keeps pulse order", saved.get("duty_pulse_order"), "5,3,4,2,1")
check("settings save keeps room settings",
      (saved.get("valve_open_minutes_1"), saved.get("room_temp_sensor_1")), (3.5, "sensor.x"))
check("settings save takes the form value, whole", repr(saved["scan_interval"]), "30")

print("\nall passed" if not failures else f"\nFAILURES: {failures}")
sys.exit(1 if failures else 0)
