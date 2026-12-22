"""Offline tests for slab upkeep pulses in the duty cycle.

Loads the real duty_cycle.py with a stubbed `.const` so no Home Assistant
install is needed.
"""

import importlib.util
import logging
import os
import sys
import types
from datetime import time

REPO = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "custom_components",
    "bestin",
)

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
const = types.ModuleType("bst.const")
const.LOGGER = logging.getLogger("test")
sys.modules["bst.const"] = const

spec = importlib.util.spec_from_file_location("bst.duty_cycle", f"{REPO}/duty_cycle.py")
dc = importlib.util.module_from_spec(spec)
sys.modules["bst.duty_cycle"] = dc
spec.loader.exec_module(dc)

failures = []


def check(label, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {label}: got {got!r}, want {want!r}")
    if not ok:
        failures.append(label)


async def _send(room, ctrl):
    pass


profile = dc.PRESET_PROFILES["duty_cycle"]
away = dc.PRESET_PROFILES["away"]

# Defaults and clamping.
check("off by default", dc.SlabUpkeep().enabled, False)
check("default ceiling", dc.SlabUpkeep().ceiling_c, 1.0)
check("clamp minutes high", dc.SlabUpkeep.clamp_minutes(999), 240.0)
check("clamp minutes bad", dc.SlabUpkeep.clamp_minutes("x"), 0.0)
check("clamp ceiling bad", dc.SlabUpkeep.clamp_ceiling(None), 1.0)
check("clamp ceiling high", dc.SlabUpkeep.clamp_ceiling(9), 3.0)

# Pulses an hour for the call estimate: at full duty a pulse and its minimum rest.
p = dc.DutyCycleController(send_command=_send)
check("no rooms, no pulses", p.pulses_per_hour(), 0.0)
p.set_preset(1, "duty_cycle")
p.get_room(1).target_duty_pct = 100.0
check("full duty", p.pulses_per_hour(), 3600.0 / (p.pulse_for(1) + profile.min_rest_s))
p.get_room(1).paused = True
check("a paused room makes none", p.pulses_per_hour(), 0.0)
p.get_room(1).paused = False
p.get_room(1).target_duty_pct = 0.0
check("at target, none", p.pulses_per_hour(), 0.0)

# Off: above target means no pulse, as before.
c = dc.DutyCycleController(send_command=_send)
c.set_preset(1, "duty_cycle")
c.set_setpoint(1, 21.5)
r1 = c.rooms[1]
r1.current_temp = 23.0
r1.sensor_temp = 21.8
pulse = c.pulse_for(1)
check("off: above target no pulse", c.rest_s(profile, 0.0, 1), None)
check("off: no upkeep flag", c.upkeep_only(1), False)

# On, once an hour: above target but within the ceiling pulses every hour.
c.set_upkeep(minutes=60)
check("on: above target pulses hourly", c.rest_s(profile, 0.0, 1), 3600.0 - pulse)
r1.target_duty_pct = 0.0
check("on: upkeep flag", c.upkeep_only(1), True)
check("telemetry upkeep flag", c.telemetry(1).get("duty_cycle_upkeep"), True)
check("telemetry rest", c.telemetry(1).get("duty_cycle_rest_s"), round(3600 - pulse))

# Exactly at the ceiling still pulses; above it does not.
r1.sensor_temp = 22.5
check("at ceiling still pulses", c.rest_s(profile, 0.0, 1), 3600.0 - pulse)
r1.sensor_temp = 22.6
check("above ceiling no pulse", c.rest_s(profile, 0.0, 1), None)
check("above ceiling no flag", c.upkeep_only(1), False)
c.set_upkeep(ceiling_c=2.0)
check("raised ceiling pulses again", c.rest_s(profile, 0.0, 1), 3600.0 - pulse)
check("minutes kept when ceiling set", c.upkeep.minutes, 60.0)

# Below target: a slow proportional rest is shortened to the upkeep interval,
# a fast one is left alone.
r1.sensor_temp = 21.45
check("slow rest shortened", c.rest_s(profile, 1.0, 1), 3600.0 - pulse)
check("fast rest kept", c.rest_s(profile, 100.0, 1), float(profile.min_rest_s))
r1.target_duty_pct = 2.5
check("below target: no upkeep flag", c.upkeep_only(1), False)

# Never shorter than the preset's minimum rest.
c.set_upkeep(minutes=5)
check("min rest floor", c.rest_s(profile, 0.0, 1), float(profile.min_rest_s))

# Upkeep wins over a sparser night cap; a denser cap is untouched.
n = dc.DutyCycleController(
    send_command=_send,
    night_setback=dc.NightSetback(enabled=True, start=time(0), end=time(23, 59, 59)),
    slab_upkeep=dc.SlabUpkeep(minutes=60),
)
n.set_preset(1, "duty_cycle")
n.set_setpoint(1, 22.0)
n.rooms[1].current_temp = 23.0
n.rooms[1].sensor_temp = 21.0
p1 = n.pulse_for(1)
if n.setback.active(__import__("datetime").datetime.now()):
    n.set_night_setback(pulses_per_hour=0.5)
    check("upkeep beats a 2 h night cap", n.rest_s(profile, 100.0, 1), 3600.0 - p1)
    n.set_night_setback(pulses_per_hour=2)
    check("2/h night cap unchanged", n.rest_s(profile, 100.0, 1), 1800.0 - p1)

# Away and Frost keep their own pace.
n.set_preset(5, "away")
n.set_setpoint(5, 16.0)
n.rooms[5].current_temp = 18.0
n.rooms[5].sensor_temp = 16.5
check("away room above target: none", n.rest_s(away, 0.0, 5), None)

# Paused (off) rooms get no upkeep flag.
n.rooms[1].sensor_temp = 22.3
n.rooms[1].target_duty_pct = 0.0
check("running room flagged", n.upkeep_only(1), True)
n.turn_off(1, 22.0)
check("paused room not flagged", n.upkeep_only(1), False)

if failures:
    print(f"\n{len(failures)} failure(s): {failures}")
    sys.exit(1)
print("\nall ok")
