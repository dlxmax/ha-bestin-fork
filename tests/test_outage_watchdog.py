"""어댑터 끊김 감시 시험 / Outage watchdog: unavailable after a grace period, notification, recovery.

Home Assistant is not installed, so its modules are stubbed; hub.py and notify.py are the real files.
Run: python3 -I tests/test_outage_watchdog.py
"""
import asyncio
import importlib.util
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

PKG = Path(__file__).resolve().parent.parent / "custom_components" / "bestin"
failures: list[str] = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        failures.append(name)


for name in ("homeassistant", "homeassistant.components", "homeassistant.config_entries", "homeassistant.const",
             "homeassistant.core", "homeassistant.helpers", "homeassistant.helpers.dispatcher",
             "homeassistant.helpers.event", "serial_asyncio_fast"):
    sys.modules[name] = MagicMock()
notif = MagicMock()
sys.modules["homeassistant.components"].persistent_notification = notif
sys.modules["homeassistant.core"].callback = lambda f: f
sys.modules["homeassistant.const"].CONF_PORT = "port"
sys.modules["homeassistant.const"].CONF_USERNAME = "username"

pkg = types.ModuleType("bestin")
pkg.__path__ = [str(PKG)]
sys.modules["bestin"] = pkg
for sub in ("const", "center", "controller", "until", "iparkapp", "errors", "iparkapp_const"):
    sys.modules[f"bestin.{sub}"] = MagicMock()
sys.modules["bestin.const"].DOMAIN = "bestin"
for sub in ("notify", "hub"):
    spec = importlib.util.spec_from_file_location(f"bestin.{sub}", PKG / f"{sub}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"bestin.{sub}"] = mod
    spec.loader.exec_module(mod)
hub_mod = sys.modules["bestin.hub"]

if not hasattr(hub_mod, "OFFLINE_GRACE"):
    print("FAIL watchdog not present in this hub.py (OFFLINE_GRACE missing)")
    sys.exit(1)

_real_sleep = asyncio.sleep


async def _fast_sleep(delay, *a, **k):  # shrink the reconnect backoff (2, 4, 8 ... 60 s)
    await _real_sleep(delay / 50)

hub_mod.asyncio = types.SimpleNamespace(**{k: getattr(asyncio, k) for k in dir(asyncio) if not k.startswith("__")})
hub_mod.asyncio.sleep = _fast_sleep
hub_mod.OFFLINE_GRACE = 1.0
hub_mod.NOTIFY_AFTER = 2.0


async def main() -> None:
    srv = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    cm = hub_mod.ConnectionManager(f"127.0.0.1:{port}")
    check("connects", await cm.connect(), True)
    check("not down while connected", cm.down_for(), None)

    entry = MagicMock(data={"host": "127.0.0.1"}, entry_id="e1")
    hub = hub_mod.BestinHub(MagicMock(), entry)
    hub.connection = cm
    dev = MagicMock()
    hub.api = MagicMock(devices={"d": dev})
    hub._watchdog()
    check("healthy: available, no notification", (hub.available, notif.async_create.called), (True, False))

    # The adapter vanishes: server gone, every reconnect refused.
    srv.close()
    await cm._close_writer()
    for _ in range(3):
        await cm.reconnect()
    check("down is tracked", cm.down_for() is not None and not cm.is_connected(), True)
    hub._watchdog()
    check("inside the grace period entities stay available", (hub.available, dev.update_callbacks.called), (True, False))

    await _real_sleep(1.1)
    hub._watchdog()
    check("after OFFLINE_GRACE entities are unavailable and refreshed",
          (hub.available, dev.update_callbacks.called, notif.async_create.called), (False, True, False))

    await _real_sleep(1.1)
    hub._watchdog()
    check("after NOTIFY_AFTER one notification", notif.async_create.call_count, 1)
    hub._watchdog()
    check("the notification does not repeat", notif.async_create.call_count, 1)
    call = notif.async_create.call_args
    message = call.args[1] if len(call.args) > 1 else call.kwargs.get("message", "")
    check("notification id is per entry and names the adapter",
          (call.kwargs.get("notification_id"), str(hub.hub_id) in message), ("bestin_unavailable_e1", True))

    # The adapter comes back on the same port.
    srv = await asyncio.start_server(lambda r, w: None, "127.0.0.1", port)
    for _ in range(10):
        await cm.reconnect()
        if cm.is_connected():
            break
    check("reconnected, down time cleared", (cm.is_connected(), cm.down_for()), (True, None))
    notif.async_dismiss.reset_mock()
    dev.update_callbacks.reset_mock()
    hub._watchdog()
    check("recovery: available, notification dismissed, entities refreshed",
          (hub.available, notif.async_dismiss.called, dev.update_callbacks.called), (True, True, True))
    srv.close()
    await cm.close()

    # 처음부터 거부된 연결은 유예 시간과 상관없이 실패여야 합니다 (설정 화면, 설정 재시도).
    # A refused first connect must report failure despite the grace period (config flow, setup retry).
    probe = hub_mod.BestinHub(MagicMock(), None)
    check("refused hub.connect() returns False", await probe.connect("127.0.0.1", port), False)


asyncio.run(main())

# The adapter-offline notification follows Home Assistant's language: Korean for ko, English only otherwise.
notify_mod = sys.modules["bestin.notify"]
for lang, want_ko in (("ko", True), ("en", False), ("de", False), (None, False)):
    notif.reset_mock()
    notify_mod.async_notify_gateway_offline(types.SimpleNamespace(config=types.SimpleNamespace(language=lang)),
                                            types.SimpleNamespace(entry_id="e"), "192.0.2.1", 5)
    kw = notif.async_create.call_args.kwargs
    has_ko = any("가" <= c <= "힣" for c in kw["title"] + kw["message"])
    check(f"offline notification language {lang!r}: Korean only if ko", has_ko, want_ko)
    check(f"offline notification language {lang!r}: carries the address", "192.0.2.1" in kw["message"], True)

print("FAILURES:", failures if failures else "none")
sys.exit(1 if failures else 0)
