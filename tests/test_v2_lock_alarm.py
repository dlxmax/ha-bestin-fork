"""Offline test: the 2.0 door lock and away mode entities.

The door lock is a lock: it shows the server's state, locks with the app's
command and refuses to unlock (the server can't). Away mode is an alarm panel:
"normal" is disarmed, "unoccupied" armed away, "occupied" armed home; it arms
away with the app's command and refuses to disarm (that's done at the wallpad).

Loads the real lock.py and alarm_control_panel.py with stubbed Home Assistant.
Run with: uv run python tests/test_v2_lock_alarm.py
"""

import asyncio
import enum
import importlib.util
import os
import sys
import types

REPO = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "custom_components",
    "bestin",
)


def _module(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


class HomeAssistantError(Exception):
    pass


class ServiceValidationError(HomeAssistantError):
    def __init__(self, *a, translation_domain=None, translation_key=None, **kw):
        super().__init__(translation_key or "")
        self.translation_domain = translation_domain
        self.translation_key = translation_key


class _State(str, enum.Enum):
    DISARMED = "disarmed"
    ARMED_AWAY = "armed_away"
    ARMED_HOME = "armed_home"
    ARMING = "arming"


class _Feature(enum.IntFlag):
    ARM_HOME = 1
    ARM_AWAY = 2


_module("homeassistant")
_module("homeassistant.components")
_module("homeassistant.components.lock", DOMAIN="lock", LockEntity=type("LockEntity", (), {}))
_module(
    "homeassistant.components.alarm_control_panel",
    DOMAIN="alarm_control_panel",
    AlarmControlPanelEntity=type("AlarmControlPanelEntity", (), {}),
    AlarmControlPanelEntityFeature=_Feature,
    AlarmControlPanelState=_State,
)
_module("homeassistant.config_entries", ConfigEntry=object)
_module("homeassistant.core", HomeAssistant=object, callback=lambda f: f)
_module("homeassistant.exceptions", HomeAssistantError=HomeAssistantError, ServiceValidationError=ServiceValidationError)
_module("homeassistant.helpers")
_module("homeassistant.helpers.dispatcher", async_dispatcher_connect=lambda *a: None)
_module("homeassistant.helpers.entity_platform", AddEntitiesCallback=object)


class BestinDevice:
    """What the real base class gives these entities."""

    def __init__(self, device, hub):
        self._device = device
        self._device_info = device.info
        self.writes = []

    async def enqueue_command(self, data=None, **kwargs):
        await self._device.enqueue_command(self._device_info.device_id, data, **kwargs)

    @property
    def extra_state_attributes(self):
        return {"device_type": self._device_info.device_type}

    def async_write_ha_state(self):
        self.writes.append(getattr(self, "_attr_is_locking", None) or getattr(self, "_arming", None))


pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
_module("bst.const", DOMAIN="bestin", NEW_LOCK="locks", NEW_ALARM="alarm_control_panels")
_module("bst.device", BestinDevice=BestinDevice)
_module("bst.hub", BestinHub=object)


def _load(name):
    spec = importlib.util.spec_from_file_location(f"bst.{name}", f"{REPO}/{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"bst.{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


lock = _load("lock")
alarm = _load("alarm_control_panel")

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        failures.append(name)


def device(device_id, device_type, state):
    sent = []

    async def enqueue_command(did, data, **kwargs):
        sent.append((did, kwargs))

    info = types.SimpleNamespace(device_id=device_id, device_type=device_type, state=state)
    return types.SimpleNamespace(info=info, enqueue_command=enqueue_command, sent=sent)


async def refused(call):
    try:
        await call()
    except HomeAssistantError as ex:
        return ex
    return None


# --- door lock --------------------------------------------------------------
dev = device("bestin_doorlock_1_1", "doorlock", False)
entity = lock.BestinLock(dev, None)
check("closed reads locked", entity.is_locked, True)
dev.info.state = True
check("open reads unlocked", entity.is_locked, False)
dev.info.state = None
check("no reading yet is unknown", entity.is_locked, None)

asyncio.run(entity.async_lock())
check("lock sends the lock command", dev.sent, [("bestin_doorlock_1_1", {"lock": True})])
check("shows locking while the command runs, then clears", entity.writes, [True, None])
check("locking flag cleared", entity._attr_is_locking, False)

ex = asyncio.run(refused(entity.async_unlock))
check("unlock is refused", getattr(ex, "translation_key", None), "doorlock_no_remote_unlock")
check("unlock error is localized (has a domain)", getattr(ex, "translation_domain", None), "bestin")
check("unlock sends nothing", len(dev.sent), 1)


# a lock command the server can't carry out raises, with its own message
dev2 = device("bestin_doorlock_1_1", "doorlock", True)  # True = still open
entity2 = lock.BestinLock(dev2, None)
ex = asyncio.run(refused(entity2.async_lock))
check("a lock that stays open raises", getattr(ex, "translation_key", None), "doorlock_lock_failed")
check("the failed lock still sent its command", dev2.sent, [("bestin_doorlock_1_1", {"lock": True})])


# --- away mode --------------------------------------------------------------
dev = device("bestin_mode_1", "mode", "normal")
entity = alarm.BestinAwayMode(dev, None)
check("only arm away is offered", entity._attr_supported_features, _Feature.ARM_AWAY)
check("no code needed", (entity._attr_code_arm_required, entity._attr_code_format), (False, None))
for server, want in (
    ("normal", _State.DISARMED),
    ("unoccupied", _State.ARMED_AWAY),
    ("occupied", _State.ARMED_HOME),
    ("something new", None),
    (None, None),
):
    dev.info.state = server
    check(f"server {server!r} reads {want}", entity.alarm_state, want)
dev.info.state = "occupied"
check("attributes keep the server's word", entity.extra_state_attributes,
      {"device_type": "mode", "server_state": "occupied"})

dev.info.state = "normal"
states = []
real_enqueue = dev.enqueue_command


async def watching(did, data, **kwargs):
    states.append(entity.alarm_state)
    await real_enqueue(did, data, **kwargs)
    dev.info.state = "unoccupied"  # the server applied it


dev.enqueue_command = watching
asyncio.run(entity.async_alarm_arm_away())
check("arm away sends the away command", dev.sent, [("bestin_mode_1", {"arm": "away"})])
check("shows arming while the command runs", states, [_State.ARMING])
check("ends armed away once the server applies it", entity.alarm_state, _State.ARMED_AWAY)


# an arm command the server can't carry out raises, with its own message
dev3 = device("bestin_mode_1", "mode", "normal")  # stays normal
entity3 = alarm.BestinAwayMode(dev3, None)
ex = asyncio.run(refused(entity3.async_alarm_arm_away))
check("an arm that stays disarmed raises", getattr(ex, "translation_key", None), "away_arm_failed")
check("the failed arm still sent its command", dev3.sent, [("bestin_mode_1", {"arm": "away"})])

ex = asyncio.run(refused(entity.async_alarm_disarm))
check("disarm is refused", getattr(ex, "translation_key", None), "away_no_remote_disarm")
check("disarm sends nothing", len(dev.sent), 1)

print()
print("FAILURES:", failures if failures else "none")
sys.exit(1 if failures else 0)
