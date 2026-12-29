"""Offline test for learning the wallpad offset from recorder history.

The wallpad temperature is an attribute of the climate entity, whose state
stays "heat" for days. The fake recorder below answers like the real one:
state_changes_during_period leaves out rows where only attributes changed.
"""

import asyncio
import importlib
import logging
import os
import sys
import types
from datetime import datetime, timedelta, timezone

REPO = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "custom_components",
    "bestin",
)


def module(name, **attrs):
    mod = types.ModuleType(name)
    vars(mod).update(attrs)
    sys.modules[name] = mod
    return mod


pkg = module("bst")
pkg.__path__ = [REPO]
module("bst.const", LOGGER=logging.getLogger("test"))
module("homeassistant")
module("homeassistant.const", ATTR_UNIT_OF_MEASUREMENT="unit_of_measurement",
       UnitOfTemperature=types.SimpleNamespace(FAHRENHEIT="°F"))
module("homeassistant.core", CoreState=None, HomeAssistant=None, State=None)
module("homeassistant.components")

NOW = datetime.now(timezone.utc)
CLIMATE, SENSOR = "climate.room", "sensor.room"


def row(hours_ago, state, state_changed=True, **attributes):
    at = NOW - timedelta(hours=hours_ago)
    return types.SimpleNamespace(
        state=state, attributes=attributes, last_updated=at,
        last_changed=at if state_changed else NOW - timedelta(days=3),
    )


# The wallpad read 24 a day ago, then 23 for the other 23 h, all under "heat".
ROWS = {
    CLIMATE: [row(24, "heat", False, wallpad_temperature=24.0, temperature_sensor=SENSOR),
              row(23, "heat", False, wallpad_temperature=23.0, temperature_sensor=SENSOR)],
    SENSOR: [row(24 - i / 6, "21.0" if i % 2 else "21.1") for i in range(144)],
}


def state_changes_during_period(hass, start, end, entity_id, **kw):
    rows = ROWS[entity_id]
    return {entity_id: rows[:1] + [r for r in rows[1:] if r.last_changed == r.last_updated]}


def get_significant_states(hass, start, end=None, entity_ids=None, filters=None,
                           include_start_time_state=True, significant_changes_only=True,
                           minimal_response=False, no_attributes=False):
    assert isinstance(entity_ids, list)
    out = {}
    for e in entity_ids:
        rows = ROWS[e]
        if significant_changes_only and not e.startswith("climate."):
            rows = rows[:1] + [r for r in rows[1:] if r.last_changed == r.last_updated]
        out[e] = rows
    return out


class Recorder:
    async def async_add_executor_job(self, fn, *args):
        return fn(*args)


history = module("homeassistant.components.recorder.history",
                 state_changes_during_period=state_changes_during_period,
                 get_significant_states=get_significant_states)
module("homeassistant.components.recorder", history=history,
       get_instance=lambda hass: Recorder())

dc = importlib.import_module("bst.duty_cycle")
rs = importlib.import_module("bst.room_sensor")

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got {got!r}, want {want!r}")
    if not ok:
        failures.append(name)


async def _send(room, cmd):
    return None


hass = types.SimpleNamespace(config=types.SimpleNamespace(components={"recorder"}))
c = dc.DutyCycleController(send_command=_send)
asyncio.run(rs.seed_room_history(hass, c, 5, SENSOR, CLIMATE))
st = c.get_room(5)
check("a day of samples", len(st.offset_samples) > 100, True)
check("the wallpad's change to 23 is seen", round(st.wall_offset(), 1), 2.0)
check("the last sample uses 23", round(st.offset_samples[-1][1]), 2)

print("\nFAILURES:", failures or "none")
sys.exit(1 if failures else 0)
