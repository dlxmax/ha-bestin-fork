"""Offline test for issue #26: Smart Home 2.0 device registration in setup.

The guide sent new users to center.hdc-smart.com/v3/auth/valley for their
complex code and to a Colab notebook for the UUID. Valley answers 401 without
the app's X-API-KEY (found 2026-12-07; most likely the same change that made
login need the key around 2026-11-17, #11/#12), so new users could not get past
setup. The
setup now registers the device itself, the way the official app
(com.mobiletalk.valley 1.5.4) does:

  1. Picking Smart Home 2.0 offers "register new" or "I already have a UUID".
  2. The complex dropdown comes from /v3/auth/valley, fetched with X-API-KEY.
  3. Registration posts {type: homedev, site, identifier: "dong/ho", alias}
     with X-API-KEY and a fresh app-shaped UUID as Authorization. "101동" and
     "1203호" are sent as 101/1203.
  4. Verify posts {transaction, password} with the same UUID. A wrong code
     shows the server's message and lets the user try again. Any 2xx is
     success, as in the app.
  5. After verifying, the usual 2.0 form opens with the UUID filled in, and
     submitting it logs in and creates the entry as before.
  6. A refused registration shows the server's message.
  7. If the complex list can't be fetched, the complex is typed in by hand.
  8. The existing "I already have a UUID" form has no prefilled UUID.
  9. Every step the flow shows has its strings in en.json and ko.json, and
     the new errors carry the server's message ({err}).
 10. guide/center.md no longer sends users to the 401 page or the Colab
     notebook, and names the menu entries exactly as ko.json does.

Uses the real aiohttp against a local server standing in for
center.hdc-smart.com. Run with: uv run --with aiohttp python tests/test_v2_registration.py
"""

import asyncio
import importlib.util
import json
import logging
import os
import re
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
UUID_RE = re.compile(r"^[0-9a-f]{4}-[0-9a-f]{4}-9[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{4}$")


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
    Optional=lambda key, default=UNDEFINED: ("optional", key, default),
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
# "import homeassistant.helpers.config_validation as cv" walks the attributes
# from the top package down, so link each stub to its parent.
sys.modules["homeassistant"].helpers = sys.modules["homeassistant.helpers"]
sys.modules["homeassistant.helpers"].config_validation = sys.modules[
    "homeassistant.helpers.config_validation"]
_fake("homeassistant.config_entries", ConfigFlow=_Base, OptionsFlow=_Base)
_fake("homeassistant.const", Platform=_Permissive())
ha_const = sys.modules["homeassistant.const"]
for _key in ("CONF_IP_ADDRESS", "CONF_USERNAME", "CONF_PASSWORD", "CONF_UUID",
             "CONF_SCAN_INTERVAL", "CONF_URL", "CONF_PORT", "CONF_TYPE", "CONF_HOST"):
    setattr(ha_const, _key, _key.lower().removeprefix("conf_"))
sys.modules["homeassistant.core"].callback = lambda func: func

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
for _name in ("bst.controller", "bst.until", "bst.hub", "bst.iparkapp",
              "bst.report", "bst.iparkapp_const", "bst.diagnostics"):
    _fake(_name)


def _load(modname, filename):
    spec = importlib.util.spec_from_file_location(modname, f"{REPO}/{filename}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[modname] = mod
    spec.loader.exec_module(mod)
    return mod


const = _load("bst.const", "const.py")
config_flow = _load("bst.config_flow", "config_flow.py")

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got {got!r}, want {want!r}")
    if not ok:
        failures.append(name)


def field(schema, key):
    """The (kind, key, default) marker and validator for one schema field."""
    for marker, validator in schema.items():
        if marker[1] == key:
            return marker, validator
    raise KeyError(key)


COMPLEXES = [
    {"address": "경기도 김포시 사우동", "code": "31100005", "id": 2, "location": "경기도",
     "name": "김포사우", "url": "https://igps.hdc-smart.com", "vendor": "아이파크"},
    {"address": "서울시", "code": "11000001", "id": 3, "location": "서울",
     "name": "가나다", "url": "https://x.hdc-smart.com", "vendor": "아이파크"},
    {"address": "경기도 구리시 갈매동", "code": "31080002", "id": 1, "location": "경기도",
     "name": "구리갈매역", "url": "https://igmy.hdc-smart.com", "vendor": "아이파크"},
]

calls: list[dict] = []
state = {"valley_down": False}


async def _record(request):
    body = await request.text()
    calls.append({"path": request.path, "headers": dict(request.headers),
                  "json": json.loads(body) if body and body != "V2" else body})
    return calls[-1]


async def valley(request):
    call = await _record(request)
    if state["valley_down"] or call["headers"].get("X-API-KEY") != APP_KEY:
        return web.Response(status=401)
    return web.json_response(COMPLEXES)


async def registration(request):
    call = await _record(request)
    if call["headers"].get("X-API-KEY") != APP_KEY:
        return web.Response(status=401)
    if call["json"].get("site") == "BAD":
        return web.json_response({"err": {"msg": "unknown site"}}, status=500)
    return web.json_response({"transaction": "T-1"})


async def verify(request):
    call = await _record(request)
    if call["headers"].get("X-API-KEY") != APP_KEY:
        return web.Response(status=401)
    if call["json"] != {"transaction": "T-1", "password": "123456"}:
        return web.json_response({"err": {"msg": "invalid password"}}, status=500)
    # The app takes any 2xx as success; answer 201 to make sure we do too.
    return web.json_response({"result": "ok"}, status=201)


async def login(request):
    call = await _record(request)
    return web.json_response({"access-token": "TOKEN-" + call["headers"]["Authorization"],
                              "url": "https://x.example"})


async def main():
    app = web.Application()
    app.router.add_get("/v3/auth/valley", valley)
    app.router.add_post("/v3/auth/registration", registration)
    app.router.add_post("/v3/auth/verify", verify)
    app.router.add_post("/v3/auth/login", login)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    base = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"

    # --- const.py --------------------------------------------------------
    check("real valley URL", const.V2_VALLEY_URL, "https://center.hdc-smart.com/v3/auth/valley")
    check("real registration URL", const.V2_REGISTRATION_URL,
          "https://center.hdc-smart.com/v3/auth/registration")
    check("real verify URL", const.V2_VERIFY_URL, "https://center.hdc-smart.com/v3/auth/verify")
    check("login URL unchanged", const.V2_LOGIN_URL, "https://center.hdc-smart.com/v3/auth/login")

    config_flow.V2_VALLEY_URL = f"{base}/v3/auth/valley"
    config_flow.V2_REGISTRATION_URL = f"{base}/v3/auth/registration"
    config_flow.V2_VERIFY_URL = f"{base}/v3/auth/verify"
    config_flow.V2_LOGIN_URL = f"{base}/v3/auth/login"

    sessions = []

    def make_session(hass):
        s = ClientSession()
        sessions.append(s)
        return s

    config_flow.async_create_clientsession = make_session

    # --- UUID shape -------------------------------------------------------
    uuids = {config_flow.v2_new_uuid() for _ in range(200)}
    check("UUIDs look like the app's", all(UUID_RE.match(u) for u in uuids), True)
    check("UUIDs are unique", len(uuids), 200)

    flow_cls = next(
        v for v in vars(config_flow).values()
        if isinstance(v, type) and hasattr(v, "async_step_center_v2_register")
    )

    def new_flow():
        f = object.__new__(flow_cls)
        f.hass = None
        return f

    # --- 1. version 2 opens the menu ---------------------------------------
    flow = new_flow()
    res = await flow.async_step_center({"version": const.CONF_VERSION_2})
    check("2.0 opens a menu", (res["type"], res["step_id"]), ("menu", "center_v2_start"))
    check("menu offers ID login, register and UUID", res["menu_options"],
          ["center_v2_account", "center_v2_register", "center_v2"])

    # --- 2. region, then complex dropdown ------------------------------------
    res = await flow.async_step_center_v2_register()
    check("region first", (res["type"], res["step_id"]), ("form", "center_v2_region"))
    valley_call = calls[-1]
    check("valley sends X-API-KEY", valley_call["headers"].get("X-API-KEY"), APP_KEY)
    check("valley sends a browser UA", valley_call["headers"].get("User-Agent"), const.V2_USER_AGENT)
    res = await flow.async_step_center_v2_region({"region": "경기도"})
    check("register form", (res["type"], res["step_id"]), ("form", "center_v2_register"))
    _, site_field = field(res["data_schema"], "site")
    options = site_field[1]["select"]["options"]
    check("dropdown: region only, sorted by name", [o["value"] for o in options],
          ["31080002", "31100005"])
    check("dropdown label has the address", options[0]["label"], "구리갈매역 (경기도 구리시 갈매동)")
    check("guide link placeholder", "center_guide_url" in res["description_placeholders"], True)

    # --- 3. registration --------------------------------------------------
    n = len(calls)
    res = await flow.async_step_center_v2_register(
        {"site": "31080002", "dong": " 101동", "ho": "1203 호 "})
    check("complex list not fetched again", [c["path"] for c in calls[n:]], ["/v3/auth/registration"])
    reg = calls[-1]
    uuid = reg["headers"].get("Authorization")
    check("registration sends X-API-KEY", reg["headers"].get("X-API-KEY"), APP_KEY)
    check("registration UUID looks like the app's", bool(uuid and UUID_RE.match(uuid)), True)
    check("registration body", reg["json"], {
        "type": "homedev", "site": "31080002", "identifier": "101/1203", "alias": "Home Assistant"})
    check("then asks for the wallpad code", (res["type"], res["step_id"]), ("form", "center_v2_verify"))

    # --- 4. verify: wrong code, then right code -----------------------------
    res = await flow.async_step_center_v2_verify({"code": "000000"})
    check("wrong code stays on verify", res["step_id"], "center_v2_verify")
    check("wrong code error", res["errors"], {"base": "verify_failed"})
    check("wrong code shows the server message", res["description_placeholders"]["err"], "invalid password")
    res = await flow.async_step_center_v2_verify({"code": " 123456 "})
    ver = calls[-1]
    check("verify sends X-API-KEY", ver["headers"].get("X-API-KEY"), APP_KEY)
    check("verify sends the same UUID", ver["headers"].get("Authorization"), uuid)
    check("verify body", ver["json"], {"transaction": "T-1", "password": "123456"})
    check("then the 2.0 form", (res["type"], res["step_id"]), ("form", "center_v2"))
    marker, _ = field(res["data_schema"], "uuid")
    check("UUID prefilled", marker[2], uuid)

    # --- 5. the usual 2.0 submit -------------------------------------------
    res = await flow.async_step_center_v2({"elevator_number": 1, "uuid": uuid})
    check("login used the new UUID", calls[-1]["headers"].get("Authorization"), uuid)
    check("entry created", res["type"], "create_entry")
    check("entry keyed by the UUID", flow.unique_id, uuid)
    check("entry has the session", res["data"]["session"]["access-token"], "TOKEN-" + uuid)

    # --- 6. refused registration -------------------------------------------
    flow = new_flow()
    res = await flow.async_step_center_v2_register({"site": "BAD", "dong": "1", "ho": "2"})
    check("refused stays on register", res["step_id"], "center_v2_register")
    check("refused error", res["errors"], {"base": "registration_failed"})
    check("refused shows the server message", res["description_placeholders"]["err"], "unknown site")

    # --- 7. no complex list: type the code ----------------------------------
    state["valley_down"] = True
    flow = new_flow()
    res = await flow.async_step_center_v2_register()
    _, site_field = field(res["data_schema"], "site")
    check("no list: complex is a text field", site_field, str)
    state["valley_down"] = False
    res = await flow.async_step_center_v2_register()
    check("list retried next time", res["step_id"], "center_v2_region")

    # --- 8. "I already have a UUID" is unchanged -----------------------------
    flow = new_flow()
    res = await flow.async_step_center_v2()
    marker, _ = field(res["data_schema"], "uuid")
    check("manual UUID not prefilled", marker[2] is UNDEFINED, True)

    for s in sessions:
        await s.close()
    await runner.cleanup()


logging.disable(logging.CRITICAL)
asyncio.run(main())


# --- 9. translations -------------------------------------------------------
flow_src = open(f"{REPO}/config_flow.py", encoding="utf-8").read()
step_ids = set(re.findall(r'step_id="([a-z0-9_]+)"', flow_src))
langs = {
    lang: json.load(open(f"{REPO}/translations/{lang}.json", encoding="utf-8"))["config"]
    for lang in ("en", "ko")
}
for lang, cfg in langs.items():
    steps = cfg["step"]
    check(f"{lang}: every config step has strings",
          sorted(step_ids - set(steps) - {"init", "settings", "report"}), [])
    check(f"{lang}: menu entries", sorted(steps["center_v2_start"]["menu_options"]),
          ["center_v2", "center_v2_account", "center_v2_register"])
    check(f"{lang}: register fields", sorted(steps["center_v2_register"]["data"]),
          ["dong", "ho", "site"])
    desc = steps["center_v2_register"]["description"]
    check(f"{lang}: register links the guide", "{center_guide_url}" in desc, True)
    check(f"{lang}: register shows errors", "{report}" in desc, True)
    check(f"{lang}: verify field", sorted(steps["center_v2_verify"]["data"]), ["code"])
    check(f"{lang}: verify shows errors", "{report}" in steps["center_v2_verify"]["description"], True)
    for key in ("registration_failed", "verify_failed"):
        check(f"{lang}: {key} shows the server message", "{err}" in cfg["error"].get(key, ""), True)
    new_text = json.dumps([steps[k] for k in ("center_v2_start", "center_v2_register",
                                              "center_v2_verify")], ensure_ascii=False)
    check(f"{lang}: no em dash in the new strings", "\u2014" in new_text, False)

# --- 10. guide -----------------------------------------------------------
guide = open(os.path.join(ROOT, "guide", "center.md"), encoding="utf-8").read()
v2 = guide[guide.index("### Version 2.0"):guide.index("### 엘리베이터")]
check("guide: no link to the 401 complex page", "v3/auth/valley" in guide, False)
check("guide: no Colab steps", "colab" in v2.lower(), False)
ko_menu = langs["ko"]["step"]["center_v2_start"]["menu_options"]
en_menu = langs["en"]["step"]["center_v2_start"]["menu_options"]
for key in ("center_v2_account", "center_v2_register", "center_v2"):
    check(f"guide: names '{key}' as the UI does (ko)",
          f"**{ko_menu[key].split(' / ')[0]}**" in v2, True)
    check(f"guide: names '{key}' as the UI does (en)", f"__{en_menu[key]}__" in v2, True)
check("guide: wallpad button named as in the UI",
      "**모바일 기기 등록**" in v2 and "**모바일 기기 등록**" in langs["ko"]["step"]
      ["center_v2_register"]["description"], True)
print("\nall passed" if not failures else f"\nFAILURES: {failures}")
sys.exit(1 if failures else 0)
