"""Offline tests for the night setback in the duty cycle.

Loads the real duty_cycle.py with a stubbed `.const` so no Home Assistant
install is needed.
"""

import importlib.util
import logging
import os
import sys
import types
from datetime import datetime, time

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


def at(h, m=0):
    return datetime(2026, 12, 13, h, m)


async def _send(room, ctrl):
    pass


# Window logic.
sb = dc.NightSetback(enabled=True, start=time(0, 0), end=time(5, 0))
check("inside 00-05 at 00:00", sb.active(at(0)), True)
check("inside 00-05 at 04:59", sb.active(at(4, 59)), True)
check("outside 00-05 at 05:00", sb.active(at(5)), False)
check("outside 00-05 at 23:00", sb.active(at(23)), False)
wrap = dc.NightSetback(enabled=True, start=time(23, 0), end=time(6, 0))
check("wrap 23-06 at 23:30", wrap.active(at(23, 30)), True)
check("wrap 23-06 at 03:00", wrap.active(at(3)), True)
check("wrap 23-06 at 12:00", wrap.active(at(12)), False)
check("disabled never", dc.NightSetback(enabled=False).active(at(1)), False)
check("equal times never",
      dc.NightSetback(enabled=True, start=time(1), end=time(1)).active(at(1)), False)
check("default one pulse an hour", dc.NightSetback().pulses_per_hour, 1.0)

# Parsing and clamping of option values.
check("parse HH:MM:SS", dc.NightSetback.parse_time("00:30:00", time(5)), time(0, 30))
check("parse bad -> default", dc.NightSetback.parse_time("x", time(5)), time(5))
check("parse None -> default", dc.NightSetback.parse_time(None, time(5)), time(5))
check("clamp low", dc.NightSetback.clamp_pulses(0), 0.5)
check("clamp high", dc.NightSetback.clamp_pulses(9), 4.0)
check("clamp bad", dc.NightSetback.clamp_pulses("x"), 1.0)

# The target is untouched; the rest stretches so pulses start an hour apart.
c = dc.DutyCycleController(
    send_command=_send,
    night_setback=dc.NightSetback(enabled=True, start=time(0), end=time(23, 59, 59)),
)
c.set_preset(1, "duty_cycle")
c.set_setpoint(1, 22.0)
c.set_preset(5, "away")
r1, r5 = c.rooms[1], c.rooms[5]
profile = dc.PRESET_PROFILES["duty_cycle"]
pulse = c.pulse_for(1)
check("target unchanged at night", c.target_for(r1, at(1)), 22.0)
r1.sensor_temp = 21.5
r1.current_temp = 21.0
duty = c._compute_duty(r1, profile)
r1.target_duty_pct = duty
check("duty still follows the real target", duty > 0, True)
if c.setback.active(datetime.now()):
    check("duty room: one pulse an hour", c.rest_s(profile, duty, 1), 3600.0 - pulse)
    check("full duty capped too", c.rest_s(profile, 100.0, 1), 3600.0 - pulse)
    check("above target: still no pulse", c.rest_s(profile, 0.0, 1), None)
    away = dc.PRESET_PROFILES["away"]
    check("away room keeps its pace", c.rest_s(away, 100.0, 5), float(away.min_rest_s))
    check("telemetry flags the setback", c.telemetry(1).get("duty_cycle_night_setback"), True)
    check("telemetry rest", c.telemetry(1).get("duty_cycle_rest_s"), round(3600 - pulse))
    c.set_night_setback(pulses_per_hour=2)
    check("two an hour", c.rest_s(profile, 100.0, 1), 1800.0 - pulse)
    check("a slow day rate is not shortened", c.rest_s(profile, 5.0, 1),
          max(1800.0 - pulse, pulse * 19.0))
c.set_night_setback(enabled=False)
check("off: day rest", c.rest_s(profile, 100.0, 1), float(profile.min_rest_s))
check("off: no flag", "duty_cycle_night_setback" in c.telemetry(1), False)

# set_night_setback clamps and keeps other fields.
c.set_night_setback(pulses_per_hour=8)
check("pulses clamped", c.setback.pulses_per_hour, 4.0)
check("start kept", c.setback.start, time(0))

# Half-degree setpoint: the wallpad rounds 21.5 to 22. Once that read confirms
# the command, a later 1 degree change at the wall (to 21) is a person; it
# becomes the wall setpoint pulses carry, and the HA target stays.
h = dc.DutyCycleController(send_command=_send)
h.set_preset(2, "duty_cycle")
h.set_setpoint(2, 21.5)
r2 = h.rooms[2]
h._mark_sent(r2, False, 21.5)
h.wall_report(2, False, 22.0)
check("rounded read confirms", r2.confirmed, True)
check("reference is the wallpad value", r2.sent, (False, 22.0))
h.wall_report(2, False, 21.0)
check("wall 22 -> 21 is the new wall setpoint, not the target",
      (r2.user_setpoint, r2.wall_setpoint, r2.sent), (21.5, 21.0, (False, 21.0)))
check("half step offered", dc.TARGET_STEP_C, 0.5)

if failures:
    print(f"\n{len(failures)} failure(s): {failures}")
    sys.exit(1)
print("\nall ok")
