"""Offline test: BESTIN 3.0 setup picks the tablet or phone route itself.

The 3.0 server allows tablet login at a few complexes only (UNI9999 with
device_type "tablet"); every other complex is on the phone list. Logging in
the phone way logs out the phone app on the same ID, so the user should not
pick the route by hand. Setup now goes:

  1. The app (BESTIN or iPark), with no ID yet.
  2. The complex, from both lists fetched live from the server (no login
     needed). A complex on both lists takes the tablet route.
  3. A tablet complex shows the plain login form; a phone-only complex shows
     the phone-style sign-in notice with the login fields.
  4. An unregistered ID goes on to dong/ho (the complex is not asked again),
     then the wallpad code. A registered ID ends at the login.
  5. If a list can't be fetched, no route is guessed: the step shows the
     error and fetches again on the next submit.
  6. Every step has strings in en.json and ko.json; the guide names the
     phone screen as the UI does.

Uses the real aiohttp against a local server standing in for the 3.0 server.
Run with: uv run --with aiohttp --with cryptography python tests/test_unite3_flow.py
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

const = _load("bst.const", "const.py")
config_flow = _load("bst.config_flow", "config_flow.py")
u3 = sys.modules["bst.unite3_client"]

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got {got!r}, want {want!r}")
    if not ok:
        failures.append(name)


def fields(schema):
    return [marker[1] for marker in schema]


def options(res):
    for marker, validator in res["data_schema"].items():
        if marker[1] == "site":
            return validator[1]["select"]["options"]
    return None


SITES = {
    "tablet": [{"code": "T1", "name": "Tablet Park", "location": "부산", "url": "https://t1", "version": "2"},
               {"code": "B1", "name": "Both Park", "location": "서울", "url": "https://b1", "version": "3"},
               {"name": "no code"}],
    "phone": [{"code": "P1", "name": "광주탄벌두산위브", "location": "경기", "url": "https://p1", "version": "2"},
              {"code": "B1", "name": "Both Park", "location": "서울", "url": "https://b1", "version": "3"}],
}
PW = u3.aes_password("pw")
seen: list[tuple] = []
server = {"refuse": set(), "registered": set()}


def ok(body=None):
    return {"header": {"result": True, "error_code": "", "error_text": ""}, "body": body or {}}


def err(code, text):
    return {"header": {"result": False, "error_code": code, "error_text": text}, "body": {}}


async def tr(request):
    trcode = request.match_info["tr"]
    msg = json.loads((await request.post())["message"])
    h, b = msg["header"], msg["body"]
    seen.append((trcode, h, b))
    if trcode == "UNI9999":
        if b["device_type"] in server["refuse"]:
            return web.json_response(err("UNI9999COM0002", "system error"))
        return web.json_response(ok({"siteInfoList": SITES[b["device_type"]]}))
    if trcode == "UNI0001":
        if b["loginPasswd"] != PW:
            return web.json_response(err("UNI0001MES0030", "wrong password"))
        return web.json_response(ok({"mbrBaseInfo": {"mbrId": b["loginId"].upper()},
                                     "tokenInfo": {"tknVal": "a", "refreshTknVal": "b"}}))
    if trcode == "UNI1004":
        if h["authorization"] not in server["registered"]:
            return web.json_response(ok({"isSuccess": False, "returnMsg": "등록된 장치가 없어요"}))
        return web.json_response(ok({"accessToken": "TOK", "siteCode": "P1", "identifier": "101/202",
                                     "siteName": "Some Park"}))
    if trcode == "UNI1002":
        return web.json_response(ok({"transaction": "TX"}))
    if trcode == "UNI1003":
        if b["password"] != "123456":
            return web.json_response(err("UNI1003E", "wrong code"))
        server["registered"].add(h["authorization"])
        return web.json_response(ok())
    if trcode == "UNI0030":
        return web.json_response(ok())
    return web.json_response(err("UNKNOWN", trcode))


def calls(trcode):
    return [(h, b) for t, h, b in seen if t == trcode]


async def main():
    app = web.Application()
    app.router.add_post("/{tr}.json", tr)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    base = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"

    sessions = []

    def make_session(hass):
        s = ClientSession()
        sessions.append(s)
        return s

    config_flow.async_create_clientsession = make_session
    real_client = config_flow.Unite3Client
    config_flow.Unite3Client = lambda *a, **kw: real_client(*a, server=base, **kw)

    flow_cls = next(v for v in vars(config_flow).values()
                    if isinstance(v, type) and hasattr(v, "async_step_unite3_site"))

    def new_flow():
        f = object.__new__(flow_cls)
        f.hass = None
        return f

    # --- 1. app first, no ID yet -------------------------------------------
    flow = new_flow()
    res = await flow.async_step_unite3()
    check("app step", res["step_id"], "unite3")
    check("app step asks only the app", fields(res["data_schema"]), ["app"])
    (_, app_sel), = res["data_schema"].items()
    check("two apps, no route choice", app_sel[1]["select"]["options"], ["bestin", "ipark"])

    # --- 2. both lists, merged --------------------------------------------
    seen.clear()
    res = await flow.async_step_unite3({"app": "bestin"})
    check("then the complex", res["step_id"], "unite3_site")
    check("both lists asked, no login",
          sorted((h["appType"], b["device_type"]) for h, b in calls("UNI9999")),
          [("bhpad", "tablet"), ("bstin", "phone")])
    check("no login before the complex", calls("UNI0001"), [])
    check("merged, sorted, each once", options(res),
          [{"value": "P1", "label": "경기 광주탄벌두산위브"},
           {"value": "T1", "label": "부산 Tablet Park"},
           {"value": "B1", "label": "서울 Both Park"}])
    check("asks only the complex", fields(res["data_schema"]), ["site"])

    # --- 3. tablet complex: plain login, then registration -----------------
    res = await flow.async_step_unite3_site({"site": "T1"})
    check("tablet complex: login form", res["step_id"], "unite3_login")
    check("login asks ID and password", fields(res["data_schema"]), ["username", "password"])
    res = await flow.async_step_unite3_login({"username": "main", "password": "pw"})
    check("unregistered: dong/ho", res["step_id"], "unite3_register")
    check("complex not asked again", fields(res["data_schema"]), ["dong", "ho"])
    seen.clear()
    res = await flow.async_step_unite3_register({"dong": "101동", "ho": "202호"})
    check("then the wallpad code", res["step_id"], "unite3_verify")
    (h, b), = calls("UNI1002")
    check("code request: picked complex", (b["site"], b["identifier"], h["uniteDiv"]),
          ("T1", "101/202", "2"))
    check("code request: tablet headers", (h["appType"], "pageId" in h), ("bhpad", False))
    res = await flow.async_step_unite3_verify({"code": "123456"})
    check("tablet entry created", res["type"], "create_entry")
    check("tablet entry profile", res["data"]["unite3"]["vendor"], "bestin")
    check("tablet auth", calls("UNI1004")[-1][0]["authorization"], "bestin_MAIN_TABLET")

    # --- 4. a complex on both lists takes the tablet route -----------------
    flow = new_flow()
    await flow.async_step_unite3({"app": "bestin"})
    res = await flow.async_step_unite3_site({"site": "B1"})
    check("both lists: tablet", (res["step_id"], flow._unite3["pad_key"]), ("unite3_login", "bestin"))

    # --- 5. phone-only complex: the notice, a family ID ------------------------
    flow = new_flow()
    await flow.async_step_unite3({"app": "bestin"})
    res = await flow.async_step_unite3_site({"site": "P1"})
    check("phone complex: notice step", res["step_id"], "unite3_phone")
    check("notice names the complex", res["description_placeholders"]["site"], "광주탄벌두산위브")
    check("notice has the login fields", fields(res["data_schema"]), ["username", "password"])
    res = await flow.async_step_unite3_phone({"username": "ha", "password": "nope"})
    check("wrong password stays", (res["step_id"], res["errors"]), ("unite3_phone", {"base": "login_failed"}))
    seen.clear()
    res = await flow.async_step_unite3_phone({"username": "ha", "password": "pw"})
    check("phone login headers", (calls("UNI0001")[0][0]["appType"], calls("UNI0001")[0][0]["pageId"]),
          ("bstin", "LO0020"))
    check("unregistered: dong/ho", res["step_id"], "unite3_register")
    seen.clear()
    res = await flow.async_step_unite3_register({"dong": "101", "ho": "202"})
    (h, b), = calls("UNI1002")
    check("phone code request", (b["site"], h["appType"], h["pageId"]), ("P1", "bstin", "LO0015"))
    res = await flow.async_step_unite3_verify({"code": "123456"})
    check("phone device type", calls("UNI1003")[0][1]["device_type"], "Phone")
    check("phone entry created", res["type"], "create_entry")
    check("phone entry profile", res["data"]["unite3"]["vendor"], "bestin_phone")
    check("phone auth", calls("UNI1004")[-1][0]["authorization"], "bestin_HA_PHONE")

    # --- 6. an ID already registered ends at the login ----------------------
    flow = new_flow()
    await flow.async_step_unite3({"app": "bestin"})
    await flow.async_step_unite3_site({"site": "P1"})
    seen.clear()
    res = await flow.async_step_unite3_phone({"username": "ha", "password": "pw"})
    check("registered ID: entry at once", res["type"], "create_entry")
    check("registered ID: no code request", calls("UNI1002"), [])

    # --- 7. iPark ------------------------------------------------------------
    flow = new_flow()
    seen.clear()
    await flow.async_step_unite3({"app": "ipark"})
    check("iPark lists", sorted(h["appType"] for h, _ in calls("UNI9999")), ["ihpad", "ipark"])
    res = await flow.async_step_unite3_site({"site": "P1"})
    check("iPark phone profile", (res["step_id"], flow._unite3["pad_key"]), ("unite3_phone", "ipark_phone"))

    # --- 8. a refused list: no guess, fetch again ----------------------------
    server["refuse"] = {"tablet"}
    flow = new_flow()
    res = await flow.async_step_unite3({"app": "bestin"})
    check("refused list: stays", res["step_id"], "unite3_site")
    check("refused list: error", res["errors"], {"base": "unite3_sites_failed"})
    check("refused list: server message", "system error" in res["description_placeholders"]["err"], True)
    check("refused list: no complex offered", fields(res["data_schema"]), [])
    server["refuse"] = set()
    res = await flow.async_step_unite3_site({})
    check("next submit fetches again", [o["value"] for o in options(res)], ["P1", "T1", "B1"])
    check("no error then", res["errors"], {})

    for s in sessions:
        await s.close()
    await runner.cleanup()


logging.disable(logging.CRITICAL)
asyncio.run(main())

# --- 9. translations ---------------------------------------------------------
flow_src = open(f"{REPO}/config_flow.py", encoding="utf-8").read()
step_ids = set(re.findall(r'step_id="([a-z0-9_]+)"', flow_src)) | {"unite3_login", "unite3_phone"}
for lang in ("en", "ko"):
    tr_file = json.load(open(f"{REPO}/translations/{lang}.json", encoding="utf-8"))
    cfg = tr_file["config"]
    steps = cfg["step"]
    check(f"{lang}: every config step has strings",
          sorted(step_ids - set(steps) - {"init", "settings", "report"}), [])
    check(f"{lang}: app step fields", sorted(steps["unite3"]["data"]), ["app"])
    check(f"{lang}: site step fields", sorted(steps["unite3_site"]["data"]), ["site"])
    for key in ("unite3_login", "unite3_phone"):
        check(f"{lang}: {key} fields", sorted(steps[key]["data"]), ["password", "username"])
    check(f"{lang}: register fields", sorted(steps["unite3_register"]["data"]), ["dong", "ho"])
    check(f"{lang}: phone notice names the complex", "{site}" in steps["unite3_phone"]["description"], True)
    for key in ("unite3", "unite3_site", "unite3_login", "unite3_phone", "unite3_register"):
        check(f"{lang}: {key} shows errors", "{report}" in steps[key]["description"], True)
    check(f"{lang}: list error shows the message", "{err}" in cfg["error"]["unite3_sites_failed"], True)
    check(f"{lang}: app options", sorted(tr_file["selector"]["unite3_app"]["options"]), ["bestin", "ipark"])
    new_text = json.dumps([steps[k] for k in ("unite3", "unite3_site", "unite3_login", "unite3_phone",
                                              "unite3_register")], ensure_ascii=False)
    check(f"{lang}: no em dash", "\u2014" in new_text, False)

# --- 10. guide ---------------------------------------------------------------
guide = open(os.path.join(ROOT, "guide", "bestin3.md"), encoding="utf-8").read()
ko_title = json.load(open(f"{REPO}/translations/ko.json", encoding="utf-8"))["config"]["step"]["unite3_phone"]["title"]
en_title = json.load(open(f"{REPO}/translations/en.json", encoding="utf-8"))["config"]["step"]["unite3_phone"]["title"]
check("guide names the phone screen (ko)", f"**{ko_title.split(' / ')[0]}**" in guide, True)
check("guide names the phone screen (en)", f"**{en_title}**" in guide, True)
check("guide: no route to pick", "(휴대폰)" in guide or "(phone)" in guide, False)

print("\nall passed" if not failures else f"\nFAILURES: {failures}")
sys.exit(1 if failures else 0)
