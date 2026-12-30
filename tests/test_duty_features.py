"""Offline tests for per-room night pulses, the steady-state trim and boost.

Loads the real duty_cycle.py with a stubbed `.const` so no Home Assistant
install is needed.
"""

import importlib.util
import logging
import os
import sys
import types
from datetime import datetime, time, timedelta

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


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got {got!r}, want {want!r}")
    if not ok:
        failures.append(name)


def near(name, got, want, tol=1e-6):
    ok = got is not None and abs(got - want) <= tol
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got {got!r}, want ~{want!r}")
    if not ok:
        failures.append(name)


async def _send(room, cmd):
    return None


def controller(**kw):
    c = dc.DutyCycleController(
        send_command=_send,
        night_setback=dc.NightSetback(
            enabled=True, start=time(0, 0), end=time(23, 59, 59), pulses_per_hour=2.0
        ),
        **kw,
    )
    for room in (1, 5):
        c.set_preset(room, "duty_cycle")
        c.set_setpoint(room, 22.0)
        st = c.rooms[room]
        st.current_temp = 21.0
        st.sensor_temp = 21.8
        st.sensor_at = datetime.now()
    return c


profile = dc.PRESET_PROFILES["duty_cycle"]

# --- per-room night pulses -------------------------------------------------
c = controller(room_night_pulses={5: "3", 1: "house", 2: "off"})
check("house value for room 1", c.night_pulses_for(1), 2.0)
check("room 5 own value", c.night_pulses_for(5), 3.0)
check("room 2 exempt", c.night_pulses_for(2), None)
check("saved setting room 1 is house", c.room_night_setting(1), None)
pulse = c.pulse_for(5)
rest5 = c.rest_s(profile, 50.0, 5)
near("room 5 night rest = 3600/3 - pulse", rest5, 3600 / 3 - pulse)
rest1 = c.rest_s(profile, 50.0, 1)
near("room 1 night rest = 3600/2 - pulse", rest1, 3600 / 2 - pulse)
c.set_room_night_pulses(1, "off")
check("room 1 exempt now", c.night_capped(1), False)
near("exempt room rests by day rules", c.rest_s(profile, 50.0, 1), max(profile.min_rest_s, pulse * 1.0))
c.set_room_night_pulses(1, None)
check("room 1 back to house", c.night_pulses_for(1), 2.0)
check("clamp too high", dc.clamp_room_night("9"), dc.SETBACK_PULSES_RANGE[1])
check("clamp zero is exempt", dc.clamp_room_night(0), 0.0)
check("junk follows house", dc.clamp_room_night("abc"), None)

# --- trim ------------------------------------------------------------------
c = controller()
c.setback.enabled = False
st = c.rooms[1]  # sensor 21.8 vs 22.0 -> error 0.2
t0 = datetime.now()
c._update_trim(st, t0)
check("first call only stamps", st.trim_c, 0.0)
c._update_trim(st, t0 + timedelta(seconds=30))
near("30 s of 0.2 C error", st.trim_c, 0.2 * 30 / dc.TRIM_TAU_S, 1e-3)
# 8 h at 0.2 C under, 30 s ticks
t = t0 + timedelta(seconds=30)
for _ in range(int(8 * 3600 / 30)):
    t += timedelta(seconds=30)
    st.sensor_at = t
    c._update_trim(st, t)
near("8 h at 0.2 under -> ~0.2 trim", st.trim_c, 0.2, 0.01)
base = (22.0 - st.control_temp) / profile.proportional_band_c * 100
check("trim raises duty", c._compute_duty(st, profile) > base, True)
# a big gap counts as TRIM_MAX_STEP_S only
before = st.trim_c
st.sensor_at = t + timedelta(hours=5)
c._update_trim(st, t + timedelta(hours=5))
near("long gap capped", st.trim_c - before, 0.2 * dc.TRIM_MAX_STEP_S / dc.TRIM_TAU_S, 1e-3)
# far from target: hold
st.sensor_temp = 20.0
before = st.trim_c
c._update_trim(st, t + timedelta(hours=5, seconds=30))
check("held outside gate", st.trim_c, before)
# clamp
st.sensor_temp = 21.3
st.trim_c = dc.TRIM_MAX_C
c._update_trim(st, t + timedelta(hours=5, seconds=60))
check("clamped at max", st.trim_c, dc.TRIM_MAX_C)
# blocked by the wall setpoint: no build-up, but it may still come down
tb = t + timedelta(hours=5, seconds=90)
kept = dict(vars(st))
target = c.target_for(st)
st.wall_low = True
st.trim_c = 0.2
st.sensor_temp = target - 0.3
c._update_trim(st, tb)
check("blocked and cold: held", st.trim_c, 0.2)
st.sensor_temp = target + 0.3
c._update_trim(st, tb + timedelta(seconds=30))
check("blocked and warm: comes down", st.trim_c < 0.2, True)
st.wall_low = False
low = st.trim_c
st.sensor_temp = target - 0.3
c._update_trim(st, tb + timedelta(seconds=60))
check("open again: builds", st.trim_c > low, True)
# a quiet sensor: held both ways while estimating, builds again once it reports
tq = tb + timedelta(hours=3)
for name, temp in (("cold", target - 0.3), ("warm", target + 0.3)):
    st.sensor_temp = temp
    st.sensor_at = tq - timedelta(hours=2)
    st.trim_at = tq - timedelta(seconds=30)
    st.trim_c = 0.2
    c._update_trim(st, tq)
    check(f"estimating and {name}: held", st.trim_c, 0.2)
st.sensor_temp = target - 0.3
st.sensor_at = tq
c._update_trim(st, tq + timedelta(seconds=30))
near("reporting again: builds, no catch-up", st.trim_c, 0.2 + 0.3 * 30 / dc.TRIM_TAU_S, 1e-6)
# a room with no sensor runs on the wallpad and still trims
st.sensor_temp = st.sensor_at = None
st.current_temp = target - 0.3
low = st.trim_c
c._update_trim(st, tq + timedelta(seconds=60))
check("no sensor: builds", st.trim_c > low, True)
vars(st).update(kept)
# away: no trim in duty
c.set_preset(1, "away")
st = c.rooms[1]
st.trim_c = 0.4
st.current_temp = 15.0
st.sensor_temp = 15.0
st.sensor_at = datetime.now()
near("away ignores trim", c._compute_duty(st, dc.PRESET_PROFILES["away"]),
     (16.0 - 15.0) / 3.0 * 100, 1e-6)
# night cap holds the trim
c = controller()
st = c.rooms[5]
c._update_trim(st, t0)
c._update_trim(st, t0 + timedelta(seconds=30))
check("night capped: held", st.trim_c, 0.0)

# --- boost -----------------------------------------------------------------
c = controller(boost_minutes=30)
check("boost length option", c.boost_minutes, 30.0)
check("start boost", c.start_boost(1), True)
st = c.rooms[1]
check("boosting", c.boosting(st), True)
check("not night capped while boosting", c.night_capped(1), False)
check("boost duty 100", c._compute_duty(st, profile), 100.0)
near("boost rest = min rest", c.rest_s(profile, 100.0, 1), float(profile.min_rest_s))
st.sensor_temp = 23.5
st.sensor_at = datetime.now()
check("boost holds above ceiling", c._compute_duty(st, profile), 0.0)
until = c.boost_until(1)
check("boost ends ~30 min out", 29 * 60 < (until - datetime.now()).total_seconds() <= 30 * 60, True)
check("telemetry has boost", "duty_cycle_boost_until" in c.telemetry(1), True)
c.cancel_boost(1)
check("cancel", c.boost_until(1), None)
c.start_boost(1)
c.set_preset(1, "duty_cycle")
check("preset change ends boost", c.boost_until(1), None)
c.start_boost(1)
c.turn_off(1, 22.0)
check("turning off ends boost", c.boost_until(1), None)
check("paused room cannot boost", c.start_boost(1), False)
check("unknown room cannot boost", c.start_boost(9), False)
# expiry in the tick
import asyncio

c2 = controller()
c2.start_boost(5)
c2.rooms[5].boost_until = datetime.now() - timedelta(seconds=1)
asyncio.run(c2._tick())
check("expired boost cleared by tick", c2.rooms[5].boost_until, None)
# restore
c3 = controller()
c3.restore_extras(5, 0.31, datetime.now() + timedelta(minutes=10))
check("trim restored", c3.rooms[5].trim_c, 0.31)
check("boost restored", c3.boost_until(5) is not None, True)
c3.restore_extras(1, 9, datetime.now() - timedelta(minutes=1))
check("trim restore clamped", c3.rooms[1].trim_c, dc.TRIM_MAX_C)
check("ended boost dropped", c3.boost_until(1), None)
# ---- minimum rest: Duty cycle preset only, night cap and upkeep still apply
c = controller()
c.setback.enabled = False
duty_p, away_p, frost_p = (
    dc.PRESET_PROFILES[p] for p in ("duty_cycle", "away", "frost")
)
check("min rest default", c.rest_s(duty_p, 100, 1), 900.0)
c = controller(min_rest_minutes=10)
c.setback.enabled = False
check("min rest option", c.rest_s(duty_p, 100, 1), 600.0)
c.set_min_rest_minutes(8)
check("min rest set", c.rest_s(duty_p, 100, 1), 480.0)
check("min rest: low duty still rests longer", c.rest_s(duty_p, 10, 1), 2700.0)
check("min rest: away keeps its own", c.rest_s(away_p, 100, 1), 1200.0)
check("min rest: frost keeps its own", c.rest_s(frost_p, 100, 1), 1800.0)
st = c.rooms[1]
st.last_sent_phase = False
now = datetime.now()
st.phase_started_at = now - timedelta(minutes=9)
check("min rest: opens after 9 min at 8", c._decide_phase(st, duty_p, 100, now), True)
c.set_min_rest_minutes(20)
check("min rest: still resting at 20", c._decide_phase(st, duty_p, 100, now), None)
c.upkeep.minutes = 10
check("min rest holds over upkeep", c.rest_s(duty_p, 0, 1), 1200.0)
c.upkeep.minutes = 0
c.set_min_rest_minutes(5)
c.setback.enabled = True
check("min rest: night cap still applies", c.rest_s(duty_p, 100, 1), 1500.0)
for value, want in ((1, 5.0), (99, 60.0), ("bad", 15.0), (None, 15.0)):
    check(f"min rest clamp {value}", dc.clamp_min_rest_minutes(value), want)

check("boost clamp", dc.clamp_boost_minutes(1), dc.BOOST_MIN_RANGE[0])

if failures:
    print(f"\n{len(failures)} failure(s): {failures}")
    sys.exit(1)
print("\nall ok")
