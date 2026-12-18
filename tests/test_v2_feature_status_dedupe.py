"""Offline test: feature status-read failures log once, not every poll.

Issue #24 showed ventil/gas lines like

    ERRO Failed to get ventil status: {'result': 'fail', ...}
    ERRO Failed to get gas status: {'result': 'fail', ...}

The request itself returns HTTP 200; the body carries result:fail, which means
the cloud could not read the device (a device that is merely off comes back
result:ok with state 'unknown'). The official app (iPark Smart Home 2.0 1.5.4)
reads status on a screen and, on result:fail, pops a single presentAlert; it
does not poll. We poll in the background, so the fix is to log the error once
per failure and again on recovery, not on every poll. A first failure is
common right after startup and usually reads fine a minute later, so it
only says it will retry; the error comes when the retry fails too.

Uses real aiohttp against a local test server, Home Assistant stubbed.
Run with: uv run --with aiohttp python tests/test_v2_feature_status_dedupe.py
"""

import asyncio
import importlib.util
import logging
import os
import sys
import types

from aiohttp import web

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

    def __iter__(self):
        return iter(())


def _fake(name):
    mod = types.ModuleType(name)
    mod.__getattr__ = lambda attr: _Permissive()
    sys.modules[name] = mod
    return mod


for _name in (
    "xmltodict",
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
):
    _fake(_name)

ha_const = sys.modules["homeassistant.const"]
for _key in ("CONF_IP_ADDRESS", "CONF_USERNAME", "CONF_PASSWORD", "CONF_UUID",
             "CONF_SCAN_INTERVAL", "CONF_URL"):
    setattr(ha_const, _key, _key.lower().removeprefix("conf_"))
ha_const.ATTR_STATE = "state"
sys.modules["homeassistant.core"].callback = lambda func: func

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
for _name in ("bst.const", "bst.controller", "bst.until"):
    _fake(_name)
LOGGER = logging.getLogger("test")
sys.modules["bst.const"].LOGGER = LOGGER
sys.modules["bst.const"].CONF_SESSION = "session"
sys.modules["bst.const"].BRAND_PREFIX = "bestin"
sys.modules["bst.const"].FEATURE_STATUS_RETRY_SECONDS = 60
sys.modules["bst.const"].READ_BACKOFF_THRESHOLD = 5
sys.modules["bst.const"].READ_BACKOFF_SECONDS = 3600
sys.modules["bst.const"].V2_USER_AGENT = "Mozilla/5.0 (Linux; Android 14; K) AppleWebKit/537.36"
for _key, _val in (("SPEED_STR_LOW", "low"), ("SPEED_STR_MEDIUM", "mid"),
                   ("SPEED_STR_HIGH", "high")):
    setattr(sys.modules["bst.const"], _key, _val)


def _load(modname, filename):
    spec = importlib.util.spec_from_file_location(modname, f"{REPO}/{filename}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[modname] = mod
    spec.loader.exec_module(mod)
    return mod


center = _load("bst.center", "center.py")

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got {got!r}, want {want!r}")
    if not ok:
        failures.append(name)


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records: list[tuple[int, str]] = []

    def emit(self, record):
        self.records.append((record.levelno, record.getMessage()))

    def of(self, level, needle):
        return [m for lvl, m in self.records if lvl == level and needle in m]


# The server returns result:fail while "down" is set, result:ok otherwise.
server = {"down": True}


async def gas_handler(request):
    if server["down"]:
        return web.json_response({"result": "fail", "map": None, "units": None})
    return web.json_response(
        {"result": "ok", "units": [{"unit": "gas1", "state": "off", "mode": ""}]}
    )


# Reads in flight, to check startup reads go one at a time.
flight = {"now": 0, "max": 0, "seen": []}


async def paced_handler(request):
    flight["now"] += 1
    flight["max"] = max(flight["max"], flight["now"])
    flight["seen"].append(request.path_qs)
    await asyncio.sleep(0.02)
    flight["now"] -= 1
    return web.json_response({"result": "ok", "units": []})


async def broken_handler(request):
    return web.Response(status=500, text='{"err":{"msg":"read tcp: i/o timeout"}}\n')


list_state = {"broken": True}


async def list_handler(request):
    if list_state["broken"]:
        return web.Response(status=500, text="dial tcp: wallpad timeout\n")
    return web.json_response({"result": "ok", "features": []})


async def main():
    app = web.Application()
    app.router.add_route("*", "/v2/api/features/apply", list_handler)
    app.router.add_route("*", "/v2/api/features/gas/1/apply", gas_handler)
    app.router.add_route("*", "/v2/api/features/ventil/1/apply", broken_handler)
    app.router.add_route("*", "/v2/api/features/{name}/{room}/apply", paced_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    class Entry:
        data = {"uuid": "UUID", "ip_address": "addr",
                "session": {"url": f"http://127.0.0.1:{port}", "access-token": "TOKEN"}}
        options = {}

    class Hass:
        def create_task(self, coro):
            return asyncio.ensure_future(coro)

        async_create_task = create_task

    # Record retries instead of waiting a minute. / 1분 기다리는 대신 기록해요.
    scheduled = []
    cancelled = []

    def fake_call_later(hass, delay, action):
        scheduled.append((delay, action))
        return lambda: cancelled.append(action)

    center.async_call_later = fake_call_later

    api = center.BestinCenterAPI(Hass(), Entry(), {}, "hub", "Smart Home 2.0", lambda *a: None)
    api.set_device = lambda *a, **kw: None

    cap = _Capture()
    LOGGER.addHandler(cap)
    LOGGER.setLevel(logging.DEBUG)

    check("set starts empty", api.feature_status_failed, set())

    # Three polls while the device cannot be read.
    for _ in range(3):
        await api.fetch_feature_status("gas", 1)

    check("a failed read schedules one retry a minute later", [d for d, _ in scheduled], [60])
    check("only one retry pending per read", len(api.feature_status_retry), 1)
    # The retry fires and fails too: it does not schedule another.
    scheduled.pop()[1](None)
    await asyncio.sleep(0.05)
    check("a failed retry does not reschedule", scheduled, [])
    check("nothing pending after the retry", api.feature_status_retry, {})
    # Gas has never answered yet, so the retry's failure is a warning.
    check("one WARNING for three failing polls", len(cap.of(logging.WARNING, "Failed to get gas status")), 1)
    check("the WARNING comes from the retry", len(cap.of(logging.WARNING, "also on the retry")), 1)
    check("the WARNING says what result:fail means",
          len(cap.of(logging.WARNING, "the cloud couldn't reach the device")), 1)
    check("the first failure only says it will retry",
          len(cap.of(logging.INFO, "Couldn't read gas status (gas/1), retrying in 60 s")), 1)
    check("key marked failed", "gas/1" in api.feature_status_failed, True)
    # The two polls while the retry was pending fail quietly.
    check("repeat failures drop to debug", len(cap.of(logging.DEBUG, "Still failing to get gas status")), 2)

    # Server recovers; the next poll clears the flag and says so once.
    server["down"] = False
    for cancel in list(api.feature_status_retry.values()):
        cancel()
    api.feature_status_retry.clear()
    scheduled.clear()
    await api.fetch_feature_status("gas", 1)

    check("key cleared on recovery", "gas/1" in api.feature_status_failed, False)
    check("a good read schedules no retry", (scheduled, api.feature_status_retry), ([], {}))
    check("one INFO on recovery", len(cap.of(logging.INFO, "gas status read recovered")), 1)
    check("no ERROR yet", len(cap.of(logging.ERROR, "Failed to get gas status")), 0)

    # It fails again later: a new episode starts with a retry, then an ERROR.
    server["down"] = True
    await api.fetch_feature_status("gas", 1)
    check("new episode first schedules a retry", [d for d, _ in scheduled], [60])
    scheduled.pop()[1](None)
    await asyncio.sleep(0.05)
    check("it worked before, so the new episode logs an ERROR", len(cap.of(logging.ERROR, "Failed to get gas status")), 1)

    # A startup-style failure that reads fine on the retry logs no ERROR.
    errors = len(cap.of(logging.ERROR, "Failed to get"))
    api.feature_status_failed.clear()
    await api.fetch_feature_status("gas", 1)
    server["down"] = False
    scheduled.pop()[1](None)
    await asyncio.sleep(0.05)
    check("a failure fixed by the retry logs no ERROR", len(cap.of(logging.ERROR, "Failed to get")), errors)
    check("and no recovery INFO either", len(cap.of(logging.INFO, "recovered")), 1)

    # Startup reads go one at a time with a gap, not as a burst.
    center.READ_GAP_SECONDS = 0.01
    await api.process_features([
        {"name": "light", "quantity": 2},
        {"name": "thermostat", "quantity": 1, "division": "3"},
        {"name": "sensor", "quantity": 1},
    ])
    check("every read was sent", flight["seen"], [
        "/v2/api/features/light/1/apply", "/v2/api/features/light/2/apply",
        "/v2/api/features/thermostat/1/apply?unit=room1",
        "/v2/api/features/thermostat/1/apply?unit=room2",
        "/v2/api/features/thermostat/1/apply?unit=room3",
    ])
    check("never more than one read in flight", flight["max"], 1)
    paths = [e["path"] for e in api.request_events]
    check("request log keeps the room of a thermostat read",
          "/v2/api/features/thermostat/1/apply?unit=room2" in paths, True)
    api.features_list = [{"name": "thermostat", "quantity": 1, "division": "6"}]
    check("feature list snapshot keeps the room count",
          api.diagnostics_snapshot()["features"],
          [{"name": "thermostat", "quantity": 1, "division": "6"}])

    # An HTTP error logs what the server said, not just "Internal Server Error".
    await api.fetch_feature_status("ventil", 1)
    check("the log shows the server's reply",
          len(cap.of(logging.INFO, "HTTP 500 from the complex server: "
                     '{"err":{"msg":"read tcp: i/o timeout"}}')), 1)

    # The device list: the server's reply, one ERROR until it recovers.
    for _ in range(3):
        await api.fetch_feature_list()
    check("device list failure shows the server's reply, once",
          cap.of(logging.ERROR, "Could not read the device list"),
          ["Could not read the device list: HTTP 500 from the complex server: "
           "dial tcp: wallpad timeout"])
    list_state["broken"] = False
    await api.fetch_feature_list()
    check("device list recovery is logged once",
          len(cap.of(logging.INFO, "Device list: read recovered")), 1)

    LOGGER.removeHandler(cap)
    await api.session.close()
    await runner.cleanup()


asyncio.run(main())
print("\nall passed" if not failures else f"\nFAILURES: {failures}")
sys.exit(1 if failures else 0)
