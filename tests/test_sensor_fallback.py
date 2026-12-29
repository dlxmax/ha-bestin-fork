"""Offline tests for the room sensor fallback in the duty cycle.

A quiet sensor holds its last value for an hour, then the wallpad estimate
(its 30 min mean minus the learned wallpad offset) gets a growing share,
x / (x + 2 h) for x past the hold, and the whole say after 12 h.
Loads the real duty_cycle.py with a stubbed `.const`.
"""

import importlib.util
import logging
import os
import sys
import types
from datetime import datetime, timedelta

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


M = timedelta(minutes=1)
H = timedelta(hours=1)
NOW = datetime.now()

# Time-weighted mean: a wallpad flipping 23/24 averages to the share of each.
s = [(NOW - 30 * M, 23.0), (NOW - 20 * M, 24.0), (NOW - 10 * M, 23.0)]
check("mean of 10 min at 24 in 30", round(dc.time_weighted_mean(s, NOW - 30 * M, NOW), 3), 23.333)
check("value before the window counts from its start",
      dc.time_weighted_mean([(NOW - 2 * H, 22.0)], NOW - 30 * M, NOW), 22.0)
check("nothing yet -> None", dc.time_weighted_mean([], NOW - 30 * M, NOW), None)


def learned(offset=2.0, wall=23.0, sensor=21.0, hours=3):
    """A controller whose room 5 learned for ``hours`` with a live sensor."""
    c = dc.DutyCycleController(send_command=_send)
    c.set_preset(5, "duty_cycle")
    st = c.rooms[5]
    t = NOW - hours * H
    while t <= NOW - 45 * M:
        c.upsert_current_temp(5, wall, now=t)
        st.sensor_temp, st.sensor_at = sensor, t
        st.learn(t)
        t += 5 * M
    return c, st


c, st = learned()
check("learns every 10 min", len(st.offset_samples), 14)
check("offset is wallpad minus sensor", st.wall_offset(), 2.0)

# Sensor last reported now: the sensor value.
st.sensor_temp, st.sensor_at = 21.0, NOW
check("fresh sensor wins", st.temp_at(NOW), 21.0)

# The wallpad now says the room warmed to 24 - 2 = 22 while the sensor is quiet.
c.upsert_current_temp(5, 24.0, now=NOW - 40 * M)
for age, want in ((0.5, 21.0), (1.0, 21.0), (2.0, 21.33), (3.0, 21.5), (6.0, 21.71),
                  (11.0, 21.83), (12.0, 22.0)):
    st.sensor_at = NOW - age * H
    check(f"quiet {age} h", st.temp_at(NOW), want)

# Quiet sensors don't teach: samples stop once it is 40 min old.
before = len(st.offset_samples)
st.learn(NOW + 20 * M)
check("no learning from a quiet sensor", len(st.offset_samples), before)

# Unavailable keeps the last value and its report time.
c2, st2 = learned()
c2.set_sensor_temp(5, 21.3, at=NOW - 10 * M)
c2.set_sensor_temp(5, None)
check("unavailable keeps the value", st2.sensor_temp, 21.3)
check("  ...and its report time", st2.sensor_at, NOW - 10 * M)

# Without a learned offset a quiet sensor moves to the wallpad itself, which
# reads high: the room errs cool instead of heating forever on a dead sensor.
c3 = dc.DutyCycleController(send_command=_send)
c3.set_preset(1, "duty_cycle")
c3.upsert_current_temp(1, 23.0, now=NOW - 40 * M)
c3.set_sensor_temp(1, 21.0, at=NOW - 30 * M)
check("no offset yet: hold first", c3.rooms[1].temp_at(NOW), 21.0)
c3.rooms[1].sensor_at = NOW - 2 * H
check("no offset yet: a third of the way to the wallpad at 2 h", c3.rooms[1].temp_at(NOW), 21.67)
c3.rooms[1].sensor_at = NOW - 3 * H
check("no offset yet: halfway at 3 h", c3.rooms[1].temp_at(NOW), 22.0)
c3.rooms[1].sensor_at = NOW - 12 * H
check("no offset yet: the wallpad after 12 h", c3.rooms[1].temp_at(NOW), 23.0)
tel3 = c3.telemetry(1)
check("  ...shown as the control temp", tel3.get("duty_cycle_control_temp"), 23.0)

# The sensor's own report rate sets the windows.
def reporting(gap_min, n=10, extra=()):
    c = dc.DutyCycleController(send_command=_send)
    c.set_preset(3, "duty_cycle")
    t = NOW - (n * gap_min + sum(extra)) * M
    for g in [gap_min] * n + list(extra):
        c.set_sensor_temp(3, 21.0, at=t)
        t += g * M
    c.set_sensor_temp(3, 21.0, at=t)
    return c.rooms[3]

fast = reporting(4)
check("a 4 min sensor keeps the 1 h hold", fast.hold_s(), dc.SENSOR_HOLD_S)
check("  ...and the 40 min fresh window", fast.fresh_s(), dc.SENSOR_FRESH_S)
hourly = reporting(60)
check("an hourly sensor holds 3 h", hourly.hold_s(), 3 * 3600)
check("  ...and counts as live for 2 h", hourly.fresh_s(), 2 * 3600)
hourly.sensor_at = NOW - 150 * M
check("  ...so 2.5 h quiet is still the sensor", hourly.sensor_weight(NOW), 0.0)
dropouts = reporting(10, n=12, extra=(240, 300))
check("dropout gaps don't stretch the windows", dropouts.report_cadence(), 600.0)
slow = reporting(600)
check("cadence is capped at 2 h", slow.report_cadence(), float(dc.CADENCE_MAX_S))
few = reporting(60, n=3)
check("too few gaps: the defaults", few.hold_s(), dc.SENSOR_HOLD_S)
c3b = dc.DutyCycleController(send_command=_send)
c3b.set_sensor_temp(3, 21.0, at=NOW - 5 * M)
c3b.set_sensor_temp(3, 21.0, at=NOW - 5 * M)
c3b.set_sensor_temp(3, None)
check("polls of the same report add no gap", c3b.rooms[3].report_gaps, [])

# No sensor ever and nothing learned: the wallpad, as before.
c4 = dc.DutyCycleController(send_command=_send)
c4.upsert_current_temp(2, 23.0)
check("no sensor at all: the wallpad", c4.rooms[2].control_temp, 23.0)
check("  ...and no room temp to show", c4.room_temp(2), None)

# Removing or changing the sensor forgets what was learned.
c5, st5 = learned()
c5.clear_sensor(5)
check("clear drops the value", (st5.sensor_temp, st5.sensor_at), (None, None))
check("clear drops the offset", st5.offset_samples, [])

# Seeding from history: rows of (time, value), sensor rows are changes.
c6 = dc.DutyCycleController(send_command=_send)
wall = [(NOW - 24 * H + i * 7 * M, 23.0 if i % 3 else 24.0) for i in range(200)]
sensor = [(NOW - 24 * H + i * 10 * M, 21.0) for i in range(140)]
n = c6.seed_sensor_history(5, wall, sensor)
check("seeded samples", n > 100, True)
check("seeded offset about 2.33", round(c6.rooms[5].wall_offset(), 1), 2.3)
# A room that already took a live sample keeps it, with history before it.
c6b = dc.DutyCycleController(send_command=_send)
c6b.upsert_current_temp(5, 24.0, now=NOW - 5 * M)
st6b = c6b.rooms[5]
st6b.sensor_temp, st6b.sensor_at = 21.0, NOW - 1 * M
st6b.learn(NOW - 1 * M)
live = list(st6b.offset_samples)
n6b = c6b.seed_sensor_history(5, wall, sensor)
check("seed after a live sample still adds history", n6b > 100, True)
check("  ...and keeps the live sample last", st6b.offset_samples[-1], live[-1])
check("  ...in time order", st6b.offset_samples == sorted(st6b.offset_samples), True)
check("seeding learns the report rate", c6.rooms[5].report_cadence(), 600.0)
c6c = dc.DutyCycleController(send_command=_send)
hourly_rows = [(NOW - 24 * H + i * H, 21.0) for i in range(24)]
c6c.seed_sensor_history(5, wall, hourly_rows)
check("an hourly sensor's history still teaches", c6c.rooms[5].wall_offset() is not None, True)
c6c.clear_sensor(5)
check("clear drops the report rate", c6c.rooms[5].report_gaps, [])

# A sensor gap over an hour in history is not learned from.
c7 = dc.DutyCycleController(send_command=_send)
sensor_gap = [(NOW - 24 * H, 21.0), (NOW - 24 * H + 10 * M, None)]
check("unavailable history teaches nothing", c7.seed_sensor_history(5, wall, sensor_gap), 0)

# Telemetry shows the offset, and while blending, the sensor age and value used.
c8, st8 = learned()
c8.upsert_current_temp(5, 23.0)
st8.sensor_temp, st8.sensor_at = 21.0, NOW - 2 * H
tel = c8.telemetry(5)
check("telemetry offset", tel.get("duty_cycle_wallpad_offset"), 2.0)
check("telemetry quiet minutes", tel.get("duty_cycle_sensor_quiet_min"), 120)
check("telemetry control temp", tel.get("duty_cycle_control_temp"), 21.0)
st8.sensor_at = datetime.now()
check("fresh sensor: no quiet fields",
      "duty_cycle_sensor_quiet_min" in c8.telemetry(5), False)

# The duty follows the blended value.
c9, st9 = learned()
c9.set_setpoint(5, 22.0)
c9.upsert_current_temp(5, 24.0)
st9.wall_samples = [(datetime.now() - H, 24.0)]
st9.sensor_temp, st9.sensor_at = 21.0, datetime.now() - 12 * H
profile = dc.PRESET_PROFILES["duty_cycle"]
check("estimate at target: no duty", c9._compute_duty(st9, profile), 0.0)
st9.sensor_at = datetime.now()
check("fresh cold sensor: duty", c9._compute_duty(st9, profile) > 0, True)

# Back from unavailable at the same value: maybe cached, so wait for one more
# report. The room was 21.0 seven hours ago; the wallpad estimate says 20.0.
def back(value):
    c, st = learned()
    c.upsert_current_temp(5, 22.0, now=NOW - 40 * M)
    st.sensor_temp, st.sensor_at = 21.0, NOW - 7 * H
    c.set_sensor_temp(5, None)
    c.set_sensor_temp(5, value, at=NOW - 20 * M)
    return c, st


c10, st10 = back(21.0)
taught = len(st10.offset_samples)
gaps = len(st10.report_gaps)
check("cached value back: report time stays", st10.sensor_at, NOW - 7 * H)
check("  ...still estimating", st10.uses_estimate(NOW), True)
c10.set_sensor_temp(5, 21.0, at=NOW - 20 * M)
check("  ...polling the same report again changes nothing", st10.sensor_at, NOW - 7 * H)
check("  ...and teaches nothing", (len(st10.offset_samples), len(st10.report_gaps)), (taught, gaps))
c10.set_sensor_temp(5, 21.0, at=NOW - 5 * M)
check("  ...a second report is trusted", (st10.sensor_at, st10.uses_estimate(NOW)), (NOW - 5 * M, False))
c10.set_sensor_temp(5, 21.0, at=NOW)
check("  ...and later ones as usual", st10.sensor_at, NOW)
c11, st11 = back(20.4)
check("a new value back is trusted at once", (st11.sensor_temp, st11.sensor_at), (20.4, NOW - 20 * M))
c12, st12 = back(21.0)
c12.set_sensor_temp(5, None)
c12.set_sensor_temp(5, 21.0, at=NOW - 5 * M)
check("lost again: the wait starts over", st12.sensor_at, NOW - 7 * H)
c13 = dc.DutyCycleController(send_command=_send)
c13.set_sensor_temp(5, None)
c13.set_sensor_temp(5, 21.0, at=NOW)
check("first value after a restart is taken", c13.rooms[5].sensor_temp, 21.0)

# The same in recorded history: blank until the value changes.
rows = [(NOW - 5 * H, 21.0), (NOW - 4 * H, None), (NOW - 3 * H, 21.0),
        (NOW - 2 * H, 21.2), (NOW - H, 21.0)]
check("history: cached value blanked", [v for _, v in dc.drop_echoes(rows)],
      [21.0, None, None, 21.2, 21.0])

if failures:
    print(f"\n{len(failures)} failure(s): {failures}")
    sys.exit(1)
print("\nall ok")
