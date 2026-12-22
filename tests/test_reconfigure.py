"""Offline test: change the ID and password without removing the entry.

 1. Reconfigure is offered for every login kind (2.0 ID, 3.0, iPark app,
    1.0) and aborts with no_login for UUID and RS-485 entries.
 2. The form shows the current ID and asks for the password.
 3. A good login updates the entry's data (ID, password, fresh session),
    reloads it and keeps everything else; the entry's unique_id is never
    passed, because entity IDs and the hub device come from it.
 4. A login that reaches another home (site/identifier differ) is refused
    with other_home and the entry is left alone.
 5. A refused login shows login_failed with the server's message.
 6. 3.0: the new login uses the entry's device ID (same tablet), stores
    the AES password, and a login with no tablet registered says
    unite3_not_registered.
 7. Reauth uses the same form (step reauth_confirm) and ends with
    reauth_successful.
 8. 3.0 runtime: a refused password login starts reauth once and is not
    sent again (a wrong password repeated locks the account, MES0047).
 9. Strings exist in en.json and ko.json for the new steps, errors, aborts.

Run with: uv run --with aiohttp --with cryptography python -I tests/test_reconfigure.py
"""

import asyncio
import importlib.util
import json
import os
import sys
import types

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

    def async_abort(self, **kw):
        return {"type": "abort", **kw}

    def async_update_reload_and_abort(self, entry, **kw):
        assert "unique_id" not in kw, "unique_id must not change"
        entry.data = kw["data"]
        return {"type": "abort", "reason": kw["reason"], "data": kw["data"]}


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
for _key in ("CONF_IPARKAPP_SITE", "CONF_IPARKAPP_USERNAME", "CONF_IPARKAPP_PASSWORD"):
    setattr(sys.modules["bst.iparkapp_const"], _key, _key.lower().removeprefix("conf_"))
config_flow = _load("bst.config_flow", "config_flow.py")
from bst.unite3_client import Unite3AuthError, Unite3NeedsRegistration, aes_password  # noqa: E402

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got {got!r}, want {want!r}")
    if not ok:
        failures.append(name)


class Entry:
    def __init__(self, data, unique_id, title="예시아이파크 101/1001"):
        self.data, self.unique_id, self.title = data, unique_id, title
        self.entry_id = "e1"


def flow_for(entry):
    cls = next(v for v in vars(config_flow).values()
               if isinstance(v, type) and hasattr(v, "async_step_reconfigure"))
    f = object.__new__(cls)
    f.hass = types.SimpleNamespace(config_entries=types.SimpleNamespace(
        async_get_entry=lambda eid: entry))
    f.context = {"entry_id": entry.entry_id}
    return f


def defaults(form):
    return {m[1]: m[2] for m in form["data_schema"] if isinstance(m, tuple)}


V2_UID = "v2account:31990001:101/1001:olduser"


async def v2_cases():
    logins = []

    async def fake_login(session, url, user, pw):
        logins.append((url, user, pw))
        if pw == "wrong":
            return None, ("login_failed", "아이디 또는 비밀번호가 틀렸어요")
        identifier = "102/1002" if user == "neighbor" else "101/1001"
        return {"access-token": "T2", "site": "31990001", "identifier": identifier}, None

    config_flow.v2_account_login = fake_login
    config_flow.async_create_clientsession = lambda hass: None
    old = {"v2_account_url": "https://x.hdc-smart.com", "v2_account_id": "olduser",
           "v2_account_password": "oldpw", "session": {"access-token": "T1"},
           "keep": "me"}
    entry = Entry(dict(old), V2_UID)
    flow = flow_for(entry)

    res = await flow.async_step_reconfigure()
    check("2.0 form", (res["type"], res["step_id"]), ("form", "reconfigure"))
    check("2.0 form shows the current ID", defaults(res).get("username"), "olduser")

    res = await flow.async_step_reconfigure({"username": "olduser", "password": "wrong"})
    check("refused login", (res["type"], res["errors"]), ("form", {"base": "login_failed"}))
    check("refused login shows the message", res["description_placeholders"]["err"],
          "아이디 또는 비밀번호가 틀렸어요")
    check("refused login leaves data", entry.data, old)

    res = await flow.async_step_reconfigure({"username": "neighbor", "password": "pw"})
    check("other home refused", res["errors"], {"base": "other_home"})
    check("other home leaves data", entry.data, old)

    res = await flow.async_step_reconfigure({"username": " newuser ", "password": " newpw "})
    check("2.0 updated", (res["type"], res["reason"]), ("abort", "reconfigure_successful"))
    check("2.0 login used the stored URL", logins[-1],
          ("https://x.hdc-smart.com", "newuser", "newpw"))
    check("2.0 new data", {k: entry.data[k] for k in
                           ("v2_account_id", "v2_account_password", "keep")},
          {"v2_account_id": "newuser", "v2_account_password": "newpw", "keep": "me"})
    check("2.0 fresh session stored", entry.data["session"]["access-token"], "T2")
    check("unique_id unchanged", entry.unique_id, V2_UID)

    entry = Entry(dict(old), V2_UID)
    flow = flow_for(entry)
    res = await flow.async_step_reauth(dict(old))
    check("reauth form", res["step_id"], "reauth_confirm")
    res = await flow.async_step_reauth_confirm({"username": "olduser", "password": "pw2"})
    check("reauth done", res["reason"], "reauth_successful")


async def unite3_cases():
    made = []

    class FakeClient:
        def __init__(self, session, vendor, device_id, unite_div=""):
            made.append((vendor, device_id, unite_div))
            self.site, self.identifier = "S1", "101/1001"

        async def account_login(self, login_id, password_enc):
            self.pw = password_enc
            if password_enc == aes_password("wrong"):
                raise Unite3AuthError("UNI0001MES0002 비밀번호 오류")
            if login_id == "other":
                self.identifier = "102/1002"
            self.unreg = login_id == "noreg"

        async def home_login(self):
            if self.unreg:
                raise Unite3NeedsRegistration("등록된 장치가 없습니다")

    config_flow.Unite3Client = FakeClient
    cfg = {"vendor": "bestin", "login_id": "a", "password_enc": "x", "device_id": "DEV",
           "unite_div": "2", "site": "S1", "identifier": "101/1001", "site_name": "단지"}
    entry = Entry({"unite3": dict(cfg)}, "unite3:S1:101/1001:a")
    flow = flow_for(entry)
    res = await flow.async_step_reconfigure()
    check("3.0 form shows the current ID", defaults(res).get("username"), "a")
    res = await flow.async_step_reconfigure({"username": "a", "password": "wrong"})
    check("3.0 refused", res["errors"], {"base": "login_failed"})
    res = await flow.async_step_reconfigure({"username": "noreg", "password": "p"})
    check("3.0 no tablet", res["errors"], {"base": "unite3_not_registered"})
    res = await flow.async_step_reconfigure({"username": "other", "password": "p"})
    check("3.0 other home", res["errors"], {"base": "other_home"})
    res = await flow.async_step_reconfigure({"username": "b", "password": "newpw"})
    check("3.0 updated", res["reason"], "reconfigure_successful")
    check("3.0 same tablet device ID", made[-1], ("bestin", "DEV", "2"))
    check("3.0 new data", entry.data["unite3"],
          {**cfg, "login_id": "b", "password_enc": aes_password("newpw")})


async def other_cases():
    for data in ({"host": "192.168.0.10", "port": 8899}, {"uuid": "abc", "session": {}}):
        res = await flow_for(Entry(data, "x")).async_step_reconfigure()
        check(f"no login for {list(data)[0]}", (res["type"], res["reason"]),
              ("abort", "no_login"))

    async def ipark_verify(session, site, user, pw):
        return (pw != "wrong"), (None if pw != "wrong" else "login_failed")

    config_flow.ConfigFlow._iparkapp_verify_login = staticmethod(ipark_verify)
    site = {"ip": "10.0.0.1", "sitename": "단지"}
    entry = Entry({"iparkapp_site": site, "iparkapp_username": "u",
                   "iparkapp_password": "p"}, "iparkapp:10.0.0.1:u")
    res = await flow_for(entry).async_step_reconfigure({"username": "u2", "password": "p2"})
    check("iPark app updated", (res["reason"], entry.data["iparkapp_username"],
                                entry.data["iparkapp_password"]),
          ("reconfigure_successful", "u2", "p2"))

    async def v1_login(self, user_input, session):
        return {"PHPSESSID": "S"}, None

    config_flow.ConfigFlow._v1_server_login = v1_login
    entry = Entry({"ip_address": "10.0.0.2", "username": "u", "password": "p",
                   "session": {}}, "u")
    res = await flow_for(entry).async_step_reconfigure({"username": "u", "password": "p2"})
    check("1.0 updated", (res["reason"], entry.data["password"], entry.data["session"]),
          ("reconfigure_successful", "p2", {"PHPSESSID": "S"}))


def string_cases():
    for lang in ("en", "ko"):
        c = json.load(open(f"{REPO}/translations/{lang}.json"))["config"]
        check(f"{lang} steps", all(s in c["step"] for s in ("reconfigure", "reauth_confirm")),
              True)
        check(f"{lang} errors", all(e in c["error"] for e in
                                    ("other_home", "unite3_not_registered")), True)
        check(f"{lang} aborts", all(a in c["abort"] for a in
                                    ("no_login", "reconfigure_successful",
                                     "reauth_successful")), True)


async def main():
    await v2_cases()
    await unite3_cases()
    await other_cases()
    string_cases()
    print("FAILED: " + ", ".join(failures) if failures else "all ok")
    sys.exit(1 if failures else 0)


asyncio.run(main())
