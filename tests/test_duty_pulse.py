"""Offline tests for the fixed-pulse, variable-rest duty cycle.

Loads the real duty_cycle.py with a stubbed `.const` so no Home Assistant
install is needed. Time is moved by shifting phase_started_at back.
"""

import asyncio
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


def make(pulse_min=None):
    sent = []

    async def send(room, ctrl):
        sent.append((room, ctrl))

    return dc.DutyCycleController(send_command=send, pulse_min=pulse_min), sent


def age(c, room, seconds):
    """Pretend the current phase started `seconds` ago."""
    c.rooms[room].phase_started_at = datetime.now() - timedelta(seconds=seconds)


def tick(c):
    asyncio.run(c._tick())


# --- pulse length option ----------------------------------------------------
check("default pulse is 3 min", make()[0].pulse_s, 180)
check("option sets the pulse", make(12)[0].pulse_s, 720)
check("too short is clamped to 2 min", make(0.5)[0].pulse_s, 120)
check("too long is clamped to 30 min", make(90)[0].pulse_s, 1800)
check("junk falls back to the default", make("x")[0].pulse_s, 180)

# --- rest formula -----------------------------------------------------------
c, _ = make(8)
comfort = dc.PRESET_PROFILES["duty_cycle"]
away = dc.PRESET_PROFILES["away"]
check("no pulse at or above target", c.rest_s(comfort, 0.0), None)
check("50 % would rest one pulse, floored to 15 min", c.rest_s(comfort, 50.0), 900.0)
check("25 % rests three pulse lengths", c.rest_s(comfort, 25.0), 1440.0)
check("10 % rests nine pulse lengths", c.rest_s(comfort, 10.0), 4320.0)
check("high duty hits the 15 min floor", c.rest_s(comfort, 90.0), 900.0)
check("away's floor is 20 min", c.rest_s(away, 50.0), 1200.0)

# --- a full pulse then a rest (comfort, 21.0 vs 22 → 50 %) -------------------
c, sent = make(8)
c.set_preset(1, "duty_cycle")
c.upsert_current_temp(1, 21.0)
tick(c)
check("first tick opens the valve at wallpad + 1", sent, [(1, "on/22")])
sent.clear()

age(c, 1, 60)
c.upsert_current_temp(1, 22.0)   # room reached target mid-pulse
tick(c)
check("the pulse runs its full length even at target", sent, [])

age(c, 1, 480)
tick(c)
check("after the pulse it closes at the user's setpoint", sent, [(1, "off/22")])
sent.clear()

c.upsert_current_temp(1, 21.0)   # 50 % again → 15 min floor
age(c, 1, 600)
tick(c)
check("no new pulse before the rest is over", sent, [])
age(c, 1, 900)
tick(c)
check("a new pulse once the rest is over", sent, [(1, "on/22")])
sent.clear()

# --- the rest follows the room as it cools ---------------------------------
c, sent = make(8)
c.set_preset(1, "duty_cycle")
c.upsert_current_temp(1, 22.0)
tick(c)
check("at target the first decision is off", sent, [(1, "off/22")])
sent.clear()
age(c, 1, 3600)
tick(c)
check("still at target: no pulse however long it rests", sent, [])
c.upsert_current_temp(1, 21.5)   # 25 % → 24 min rest, already rested an hour
tick(c)
check("once it cools, a pulse starts", sent, [(1, "on/22.5")])
check("  ...duty from the error", round(c.rooms[1].target_duty_pct, 3), 25.0)

# --- far below target: still pulse, then rest -------------------------------
c, sent = make(8)
c.set_preset(1, "duty_cycle")
c.upsert_current_temp(1, 19.0)   # 3 °C below, band 2 → 100 %
tick(c)
sent.clear()
age(c, 1, 480)
tick(c)
check("a full band below at pulse end: closes anyway", sent, [(1, "off/22")])
sent.clear()
check("  ...100 % rests the preset's minimum", c.rest_s(comfort, 100.0), 900.0)
age(c, 1, 600)
tick(c)
check("  ...no pulse before the minimum rest", sent, [])
age(c, 1, 900)
tick(c)
check("  ...then the next pulse", sent, [(1, "on/20")])
check("frost rests at least 30 min", c.rest_s(dc.PRESET_PROFILES["frost"], 100.0), 1800.0)

# --- telemetry --------------------------------------------------------------
c, _ = make(10)
c.set_preset(2, "duty_cycle")
c.set_setpoint(2, 20.0)
c.upsert_current_temp(2, 19.0)   # 1 below 20, band 2.0 → 50 %
tick(c)
check("telemetry", c.telemetry(2), {
    "duty_cycle_pct": 50.0, "duty_cycle_valve_open_s": 600,
    "duty_cycle_rest_s": 900, "duty_cycle_phase": "on",
})
c.set_preset(2, "none")
check("no telemetry on 'none'", c.telemetry(2), {})
check("no telemetry for an unknown room", c.telemetry(9), {})

# --- off pauses, on resumes -------------------------------------------------
c, sent = make()
c.set_preset(1, "duty_cycle")
c.upsert_current_temp(1, 21.0)
tick(c)
sent.clear()
c.turn_off(1, 22.0)
check("off pauses the preset", (c.is_active_for(1), c.has_preset(1), c.rooms[1].preset),
      (False, True, "duty_cycle"))
check("  ...no telemetry while paused", c.telemetry(1), {})
tick(c)
check("  ...no pulses while paused", sent, [])
check("on resumes it", c.resume(1, 23.0), True)
check("  ...at the new setpoint", (c.is_active_for(1), c.rooms[1].user_setpoint), (True, 23.0))
tick(c)
check("  ...and decides at once", sent, [(1, "on/22")])
check("nothing to resume in a room without a preset", c.resume(2, 22.0), False)
c.turn_off(1, 22.0)
c.set_preset(1, "none")
check("picking none forgets the preset", c.has_preset(1), False)
c, _ = make()
check("restart restores an off room paused",
      (c.restore_room(1, "duty_cycle", 19.0), c.has_preset(1), c.is_active_for(1)), (True, True, False))
check("restart restores a heating room running",
      (c.restore_room(2, "duty_cycle", 19.0, heating=True), c.is_active_for(2)), (True, True))
check("restart leaves 'none' alone", c.restore_room(3, "none", 21.0, heating=True), False)
c.wall_report(1, False, 19.0)
c.wall_report(1, True, 19.0)
check("a restored paused room resumes when turned on at the wall", c.is_active_for(1), True)


# --- the wall unit as a remote ----------------------------------------------
def running(preset="duty_cycle", wall=21.0, sensor=None, refresh=None):
    sent = []

    async def send(room, ctrl):
        sent.append((room, ctrl))

    c = dc.DutyCycleController(send_command=send, refresh=refresh)
    c.set_preset(1, preset)
    c.upsert_current_temp(1, wall)
    if sensor is not None:
        c.set_sensor_temp(1, sensor)
    tick(c)
    return c, sent


c, sent = running()
check("pulse at wallpad + 1", sent, [(1, "on/22")])
c.wall_report(1, True, 22.0)
check("a read matching the pulse changes nothing", c.rooms[1].last_sent_phase, True)
sent.clear()
age(c, 1, 180)
tick(c)
check("the pulse closes", sent, [(1, "off/22")])
sent.clear()
c.wall_report(1, True, 22.0)
check("a read still showing the pulse right after is stale", c.rooms[1].last_sent_phase, False)
c.rooms[1].sent_at -= timedelta(minutes=7)
started = c.rooms[1].phase_started_at
c.wall_report(1, True, 22.0)
tick(c)
check("still showing the pulse after 6 min: the off is sent again",
      (sent, c.rooms[1].user_setpoint, c.rooms[1].phase_started_at), ([(1, "off/22")], 22.0, started))
sent.clear()
c.wall_report(1, False, 22.0)
tick(c)
check("  ...once it takes, nothing more", sent, [])

c, sent = running()
c.set_setpoint(1, 23.0)
age(c, 1, 180)
tick(c)
sent.clear()
c.wall_report(1, True, 23.0)
tick(c)
check("on at the wall during a rest starts a pulse", sent, [(1, "on/22")])

c, sent = running()
age(c, 1, 180)
tick(c)
sent.clear()
c.wall_report(1, False, 24.0)
check("a new temperature at the wall becomes the target",
      (c.rooms[1].user_setpoint, c.rooms[1].preset), (24.0, "duty_cycle"))
tick(c)
check("  ...the rest carries on", sent, [])

c, sent = running()
sent.clear()
c.wall_report(1, False, 22.0)
check("off at the wall during a pulse pauses the preset",
      (c.is_active_for(1), c.has_preset(1)), (False, True))
tick(c)
check("  ...nothing sent", sent, [])
c.wall_report(1, True, 22.0)
tick(c)
check("on at the wall resumes it", sent, [(1, "on/22")])

c, sent = running("away", wall=15.0)
check("away pulses", sent, [(1, "on/16")])
c.wall_report(1, True, 22.0)
check("a new temperature at the wall ends away", (c.has_preset(1), c.rooms[1].preset),
      (False, "none"))
sent.clear()
tick(c)
check("  ...and the wallpad keeps it", sent, [])

c, sent = running("frost", wall=8.0)
c.wall_report(1, False, 9.0)
check("off at the wall under frost only ends the pulse",
      (c.is_active_for(1), c.rooms[1].last_sent_phase), (True, False))

c, sent = running(wall=21.0, sensor=21.5)
sent.clear()
c.wall_report(1, True, 21.0)
tick(c)
check("a lower target the room already meets ends the pulse", sent, [(1, "off/21")])

c, sent = running()
sent.clear()
c.wall_report(1, True, 26.0)
tick(c)
check("a higher target mid-pulse lets the pulse run",
      (sent, c.rooms[1].user_setpoint), ([], 26.0))


def echo(c):
    """Report the last command, as a wallpad that applied it would."""
    c.wall_report(1, *c.rooms[1].sent)


armed = []


async def late_change(room):
    if armed == ["late"]:
        armed.append("done")
        late.wall_report(room, True, 25.0)   # changed at the wall
    else:
        echo(late)


late, sent = running(refresh=late_change)
sent.clear()
armed[:] = ["late"]
age(late, 1, 180)
tick(late)
check("a change read just before the pulse ends is kept", sent, [(1, "off/25")])


async def rest_change(room):
    if armed == ["rest"]:
        armed.append("done")
        before.wall_report(room, False, 24.0)   # changed at the wall
    else:
        echo(before)


armed[:] = []
before, sent = running(refresh=rest_change)
age(before, 1, 180)
tick(before)              # pulse ends
sent.clear()
armed[:] = ["rest"]
age(before, 1, 3600)
tick(before)              # rest over: the read before the pulse sees the change
check("a change read just before a pulse starts is kept",
      (sent, before.rooms[1].user_setpoint), ([(1, "on/22")], 24.0))

# --- every command is read back --------------------------------------------
dc.VERIFY_DELAY_S = 0


def with_server(drop=0):
    """A wallpad that ignores the first `drop` commands (ok without applying)."""
    wall = {"state": (False, 21.0), "drop": drop}
    sent = []

    async def send(room, ctrl):
        sent.append(ctrl)
        if wall["drop"]:
            wall["drop"] -= 1
            return
        verb, temp = ctrl.split("/")
        wall["state"] = (verb == "on", float(temp))

    async def refresh(room):
        c.wall_report(room, *wall["state"])

    c = dc.DutyCycleController(send_command=send, refresh=refresh)
    c.set_preset(1, "duty_cycle")
    c.upsert_current_temp(1, 21.0)
    c.wall_report(1, *wall["state"])
    return c, sent, wall


c, sent, wall = with_server()
tick(c)
check("a command that takes is read back once", (sent, c.rooms[1].confirmed), (["on/22"], True))
age(c, 1, 180)
tick(c)
sent.clear()
wall["state"] = (True, 22.0)   # someone turns it on at 22, the pulse's number
c.rooms[1].phase_started_at = datetime.now()
c.wall_report(1, *wall["state"])
check("after a confirmed off, the pulse's own number at the wall is a person",
      (c.rooms[1].last_sent_phase, c.is_active_for(1)), (None, True))

c, sent, wall = with_server(drop=1)
tick(c)
check("a command the server ignores is sent again", (sent, c.rooms[1].confirmed, wall["state"]),
      (["on/22", "on/22"], True, (True, 22.0)))

c, sent, wall = with_server(drop=5)
tick(c)
check("  ...three tries, then it stops", (len(sent), c.rooms[1].confirmed), (3, False))

c, sent = make()
c.wall_report(1, True, 25.0)
check("no preset: wall changes are the wallpad's business", c.has_preset(1), False)

print()
print("FAILURES: " + (", ".join(failures) if failures else "none"))
sys.exit(1 if failures else 0)
