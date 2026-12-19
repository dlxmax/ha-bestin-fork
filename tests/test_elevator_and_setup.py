"""Offline tests for v1.4.23: the config-flow hub with no entry yet (issue #4),
and the center diagnostics snapshot. The two-elevator floor test (issue #2)
went with the floor sensors after v1.4.36.

Loads the real center.py and hub.py with stubbed Home Assistant / aiohttp
modules, the same way test_center_session.py does.
"""

import json
import importlib.util
import logging
import os
import sys
import types

REPO = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "custom_components",
    "bestin",
)


class _Permissive:
    def __getattr__(self, name):
        return _Permissive()

    def __call__(self, *a, **kw):
        return _Permissive()

    def __hash__(self):
        return 0

    # hub.py uses "A | B" type hints; let a stub sit on either side.
    def __or__(self, other):
        return self

    __ror__ = __or__

    def __eq__(self, other):
        return isinstance(other, _Permissive)

    def __iter__(self):
        return iter(())


def _fake(name):
    mod = types.ModuleType(name)
    mod.__getattr__ = lambda attr: _Permissive()
    sys.modules[name] = mod
    return mod


for _name in (
    "aiohttp",
    "xmltodict",
    "serial_asyncio_fast",
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.climate",
    "homeassistant.components.climate.const",
    "homeassistant.components.light",
    "homeassistant.config_entries",
    "homeassistant.const",
    "homeassistant.core",
    "homeassistant.helpers",
    "homeassistant.helpers.event",
    "homeassistant.helpers.dispatcher",
):
    _fake(_name)

sessions = []


class _FakeSession:
    def __init__(self, *a, **kw):
        self.closed = False
        self.close_calls = 0
        sessions.append(self)

    async def close(self):
        self.close_calls += 1
        self.closed = True


sys.modules["aiohttp"].ClientSession = _FakeSession
# @callback must stay identity, otherwise the decorated coroutines vanish.
sys.modules["homeassistant.core"].callback = lambda func: func

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
for _name in ("bst.const", "bst.controller", "bst.iparkapp", "bst.iparkapp_const", "bst.until"):
    _fake(_name)
# center.py 가 쓰는 2.0 읽기 설정 / 2.0 read settings center.py uses.
for _key, _val in (("DEFAULT_V2_SCAN_INTERVAL", 60), ("CONF_FREQUENT_READS", "frequent_reads"),
                   ("CONF_FREQUENT_MINUTES", "frequent_minutes"),
                   ("DEFAULT_FREQUENT_MINUTES", 5), ("FREQUENT_MINUTES_RANGE", (5, 60)),
                   ("THERMOSTAT_POLL_SECONDS", 300), ("THERMOSTAT_IDLE_POLL_SECONDS", 1800)):
    setattr(sys.modules["bst.iparkapp_const"], _key, _val)
sys.modules["bst.const"].LOGGER = logging.getLogger("test")


class BestinIparkAppError(Exception):
    pass


class IparkAppConnectionError(BestinIparkAppError):
    pass


errors_stub = types.ModuleType("bst.errors")
errors_stub.BestinIparkAppError = BestinIparkAppError
errors_stub.IparkAppConnectionError = IparkAppConnectionError
sys.modules["bst.errors"] = errors_stub


def _load(modname, filename):
    spec = importlib.util.spec_from_file_location(modname, f"{REPO}/{filename}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[modname] = mod
    spec.loader.exec_module(mod)
    return mod


center = _load("bst.center", "center.py")
hub = _load("bst.hub", "hub.py")

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got {got!r}, want {want!r}")
    if not ok:
        failures.append(name)



class _Entry:
    data = {}
    options = {}


def test_snapshot():
    api = center.BestinCenterAPI(
        _Permissive(), _Entry(), {}, "hub", "Smart Home 2.0", lambda *a: None
    )
    snap = api.diagnostics_snapshot()
    check("snapshot kind", snap["kind"], "center")
    check("no elevator stream fields",
          [k for k in snap if k.startswith("elevator_") and k != "elevator_registered"], [])
    json.dumps(snap)


def test_hub_without_entry():
    h = hub.BestinHub(_Permissive(), None)
    check("no entry -> no saved gateway mode (issue #4)", h.gateway_mode, None)
    check("conn_str uses the typed host and port", h.conn_str("10.0.0.5", 8899), "10.0.0.5:8899")


test_snapshot()
test_hub_without_entry()

if failures:
    print("\nFAILURES:", failures)
    sys.exit(1)
print("\nall passed")
