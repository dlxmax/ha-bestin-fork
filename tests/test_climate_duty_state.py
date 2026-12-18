"""Offline tests: a duty-cycled room shows heat, with heating or idle.

Loads the real climate.py with stubbed Home Assistant modules and calls its
properties on a plain object holding the device state.
"""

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


class _Any:
    def __getattr__(self, name):
        return _Any()

    def __call__(self, *a, **kw):
        return _Any()

    def __or__(self, other):
        return self


def _mod(name, **attrs):
    mod = types.ModuleType(name)
    mod.__getattr__ = lambda attr: _Any()
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod
    return mod


class _Base:
    pass


for _n in ("homeassistant", "homeassistant.components", "homeassistant.helpers"):
    _mod(_n)
_mod("homeassistant.components.climate", DOMAIN="climate", ClimateEntity=type("ClimateEntity", (), {}))
_mod(
    "homeassistant.components.climate.const",
    ATTR_HVAC_MODE="hvac_mode", ATTR_CURRENT_TEMPERATURE="current_temperature",
    ATTR_HVAC_ACTION="hvac_action", ATTR_PRESET_MODE="preset_mode",
    SERVICE_SET_TEMPERATURE="set_temperature",
    HVACMode=types.SimpleNamespace(OFF="off", HEAT="heat", COOL="cool", DRY="dry",
                                   FAN_ONLY="fan_only", AUTO="auto"),
    HVACAction=types.SimpleNamespace(HEATING="heating", IDLE="idle", OFF="off",
                                     COOLING="cooling", DRYING="drying", FAN="fan"),
)
_mod("homeassistant.config_entries")
_mod("homeassistant.const")
_mod("homeassistant.core", callback=lambda f: f)
_mod("homeassistant.helpers.dispatcher")
_mod("homeassistant.helpers.entity_platform")
_mod("homeassistant.helpers.restore_state", RestoreEntity=type("RestoreEntity", (), {}))

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
_mod("bst.const", LOGGER=logging.getLogger("test"))
_mod("bst.device", BestinDevice=type("BestinDevice", (), {}))
_mod("bst.hub")
_mod("bst.iparkapp_const")

for name in ("duty_cycle", "climate"):
    spec = importlib.util.spec_from_file_location(f"bst.{name}", f"{REPO}/{name}.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[f"bst.{name}"] = m
    spec.loader.exec_module(m)
C = sys.modules["bst.climate"].BestinClimate

failures = []


def check(label, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {label}: got {got!r}, want {want!r}")
    if not ok:
        failures.append(label)


def entity(**state):
    e = types.SimpleNamespace(_device_info=types.SimpleNamespace(state=state))
    e._duty_cycling = lambda: C._duty_cycling(e)
    return e


def show(e):
    return C.hvac_mode.fget(e), C.hvac_action.fget(e)


check("pulse: heat, heating", show(entity(
    hvac_mode="heat", preset_mode="comfort", duty_cycle_pct=100.0, duty_cycle_phase="on",
)), ("heat", "heating"))
check("rest: heat, idle (wallpad says off)", show(entity(
    hvac_mode="off", preset_mode="comfort", duty_cycle_pct=50.0, duty_cycle_phase="off",
)), ("heat", "idle"))
check("at target, no pulse yet: heat, idle", show(entity(
    hvac_mode="off", preset_mode="eco", duty_cycle_pct=0.0,
)), ("heat", "idle"))
check("preset none: wallpad's own mode", show(entity(
    hvac_mode="off", preset_mode="none",
)), ("off", None))
check("plain heat on a sensor (preset none): heat, idle", show(entity(
    hvac_mode="off", preset_mode="none", duty_cycle_pct=50.0, duty_cycle_phase="off",
)), ("heat", "idle"))
check("RS-485 keeps its own action", show(entity(
    hvac_mode="heat", preset_mode="comfort", hvac_action="idle",
)), ("heat", "idle"))

print()
print("FAILURES: " + (", ".join(failures) if failures else "none"))
sys.exit(1 if failures else 0)
