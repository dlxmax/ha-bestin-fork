"""Offline tests for the fixed-pulse, variable-rest duty cycle.

Loads the real duty_cycle.py with a stubbed `.const` so no Home Assistant
install is needed. Time is moved by shifting phase_started_at back. Pulses
send only on and off, carrying the wall setpoint (25 here) unchanged.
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


WALL_SP = 25.0


def read(c, room, temp, setpoint=WALL_SP):
    """A wallpad read: its own temperature, and on/off matching the last
    command (as a wallpad that applied it), at the wall setpoint."""
    c.upsert_current_temp(room, temp)
    st = c.rooms.get(room)
    c.wall_report(room, bool(st and st.last_sent_phase), setpoint)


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
check("no command before the wall setpoint is known", sent, [])
read(c, 1, 21.0)
tick(c)
check("first tick opens the valve, carrying the wall setpoint", sent, [(1, "on/25")])
sent.clear()

age(c, 1, 60)
read(c, 1, 22.0)   # room reached target mid-pulse
tick(c)
check("the pulse runs its full length even at target", sent, [])

age(c, 1, 480)
tick(c)
check("after the pulse it closes, still at the wall setpoint", sent, [(1, "off/25")])
sent.clear()

read(c, 1, 21.0)   # 50 % again → 15 min floor
age(c, 1, 600)
tick(c)
check("no new pulse before the rest is over", sent, [])
age(c, 1, 900)
tick(c)
check("a new pulse once the rest is over", sent, [(1, "on/25")])
sent.clear()

# --- the rest follows the room as it cools ---------------------------------
c, sent = make(8)
c.set_preset(1, "duty_cycle")
read(c, 1, 22.0)
tick(c)
check("at target the first decision is off", sent, [(1, "off/25")])
sent.clear()
age(c, 1, 3600)
tick(c)
check("still at target: no pulse however long it rests", sent, [])
read(c, 1, 21.5)   # 25 % → 24 min rest, already rested an hour
tick(c)
check("once it cools, a pulse starts", sent, [(1, "on/25")])
check("  ...duty from the error", round(c.rooms[1].target_duty_pct, 3), 25.0)

# --- far below target: still pulse, then rest -------------------------------
c, sent = make(8)
c.set_preset(1, "duty_cycle")
read(c, 1, 19.0)   # 3 °C below, band 2 → 100 %
tick(c)
sent.clear()
age(c, 1, 480)
tick(c)
check("a full band below at pulse end: closes anyway", sent, [(1, "off/25")])
sent.clear()
check("  ...100 % rests the preset's minimum", c.rest_s(comfort, 100.0), 900.0)
age(c, 1, 600)
tick(c)
check("  ...no pulse before the minimum rest", sent, [])
age(c, 1, 900)
tick(c)
check("  ...then the next pulse", sent, [(1, "on/25")])
check("frost rests at least 30 min", c.rest_s(dc.PRESET_PROFILES["frost"], 100.0), 1800.0)

# --- telemetry --------------------------------------------------------------
c, _ = make(10)
c.set_preset(2, "duty_cycle")
c.set_setpoint(2, 20.0)
read(c, 2, 19.0)   # 1 below 20, band 2.0 → 50 %
tick(c)
check("telemetry", c.telemetry(2), {
    "duty_cycle_pct": 50.0, "duty_cycle_valve_open_s": 600,
    "duty_cycle_rest_s": 900, "duty_cycle_phase": "on",
    "duty_cycle_wall_setpoint": 25.0,
})
c.set_preset(2, "none")
check("no telemetry on 'none'", c.telemetry(2), {})
check("no telemetry for an unknown room", c.telemetry(9), {})

# --- a wall setpoint too low to open the valve --------------------------------
c, sent = make()
c.set_preset(1, "duty_cycle")
read(c, 1, 23.0, setpoint=22.0)   # the wallpad reads 23, its setpoint is 22
c.set_setpoint(1, 24.0)
tick(c)
check("a low wall setpoint is still sent unchanged", sent, [(1, "on/22")])
check("  ...and flagged", c.telemetry(1).get("duty_cycle_wall_setpoint_low"), True)
read(c, 1, 23.0, setpoint=26.0)
check("  ...a higher setpoint at the wall clears it",
      c.telemetry(1).get("duty_cycle_wall_setpoint_low"), None)

# --- off pauses, on resumes -------------------------------------------------
c, sent = make()
c.set_preset(1, "duty_cycle")
read(c, 1, 21.0)
tick(c)
sent.clear()
check("off carries the wall setpoint, not the target", c.command_temp(1, 22.0), 25.0)
c.turn_off(1, 22.0)
check("off pauses the preset", (c.is_active_for(1), c.has_preset(1), c.rooms[1].preset),
      (False, True, "duty_cycle"))
check("  ...no telemetry while paused", c.telemetry(1), {})
check("  ...a paused room still carries the wall setpoint", c.command_temp(1, 23.0), 25.0)
tick(c)
check("  ...no pulses while paused", sent, [])
check("on resumes it", c.resume(1, 23.0), True)
check("  ...at the new setpoint", (c.is_active_for(1), c.rooms[1].user_setpoint), (True, 23.0))
tick(c)
check("  ...and decides at once", sent, [(1, "on/25")])
check("nothing to resume in a room without a preset", c.resume(2, 22.0), False)
c.turn_off(1, 22.0)
c.set_preset(1, "none")
check("picking none forgets the preset", c.has_preset(1), False)
check("without a preset the given temperature is sent", c.command_temp(1, 22.0), 22.0)
c, _ = make()
check("restart restores an off room paused",
      (c.restore_room(1, "duty_cycle", 19.0), c.has_preset(1), c.is_active_for(1)), (True, True, False))
check("restart restores a heating room running",
      (c.restore_room(2, "duty_cycle", 19.0, heating=True), c.is_active_for(2)), (True, True))
check("restart leaves 'none' alone", c.restore_room(3, "none", 21.0, heating=True), False)
c.wall_report(1, False, 19.0)
c.wall_report(1, True, 19.0)
check("a restored paused room resumes when turned on at the wall", c.is_active_for(1), True)


# --- the wall unit ------------------------------------------------------------
def running(preset="duty_cycle", wall=21.0, sensor=None, refresh=None, setpoint=WALL_SP):
    sent = []

    async def send(room, ctrl):
        sent.append((room, ctrl))

    c = dc.DutyCycleController(send_command=send, refresh=refresh)
    c.set_preset(1, preset)
    c.upsert_current_temp(1, wall)
    c.wall_report(1, False, setpoint)
    if sensor is not None:
        c.set_sensor_temp(1, sensor)
    tick(c)
    return c, sent


c, sent = running()
check("pulse carries the wall setpoint", sent, [(1, "on/25")])
c.wall_report(1, True, 25.0)
check("a read matching the pulse changes nothing", c.rooms[1].last_sent_phase, True)

c, sent = running()
c.set_setpoint(1, 23.0)
age(c, 1, 180)
tick(c)
sent.clear()
c.wall_report(1, False, 25.0)   # the off took
c.wall_report(1, True, 25.0)    # then someone turns it on at the wall
tick(c)
check("on at the wall during a rest starts a pulse", sent, [(1, "on/25")])

c, sent = running()
age(c, 1, 180)
tick(c)
sent.clear()
c.wall_report(1, False, 27.0)
check("a new temperature at the wall is not the target",
      (c.rooms[1].user_setpoint, c.rooms[1].preset, c.rooms[1].wall_setpoint),
      (22.0, "duty_cycle", 27.0))
age(c, 1, 3600)
tick(c)
check("  ...the next pulse carries it", sent, [(1, "on/27")])

c, sent = running()
sent.clear()
c.wall_report(1, True, 25.0)    # the on took
c.wall_report(1, False, 25.0)   # then someone turns it off at the wall
check("off at the wall during a pulse pauses the preset",
      (c.is_active_for(1), c.has_preset(1)), (False, True))
tick(c)
check("  ...nothing sent", sent, [])
c.wall_report(1, True, 25.0)
tick(c)
check("on at the wall resumes it", sent, [(1, "on/25")])

c, sent = running("away", wall=15.0)
check("away pulses", sent, [(1, "on/25")])
c.wall_report(1, True, 22.0)
check("a new temperature at the wall ends away", (c.has_preset(1), c.rooms[1].preset),
      (False, "none"))
sent.clear()
tick(c)
check("  ...and the wallpad keeps it", sent, [])

c, sent = running("frost", wall=8.0)
c.wall_report(1, True, 25.0)
c.wall_report(1, False, 25.0)
check("off at the wall under frost only ends the pulse",
      (c.is_active_for(1), c.rooms[1].last_sent_phase), (True, False))

# --- the one check read after an off -----------------------------------------
dc.CHECK_DELAY_S = 0


def with_server(drop=0):
    """A wallpad that ignores the first `drop` commands (ok without applying)."""
    wall = {"state": (False, 25.0), "drop": drop}
    sent, reads = [], []

    async def send(room, ctrl):
        sent.append(ctrl)
        if wall["drop"]:
            wall["drop"] -= 1
            return
        verb, temp = ctrl.split("/")
        wall["state"] = (verb == "on", float(temp))

    async def refresh(room):
        reads.append(room)
        c.wall_report(room, *wall["state"])

    c = dc.DutyCycleController(send_command=send, refresh=refresh)
    c.set_preset(1, "duty_cycle")
    c.upsert_current_temp(1, 21.0)
    c.wall_report(1, *wall["state"])
    return c, sent, reads, wall


def past(c, seconds):
    """Pretend the last command went out `seconds` ago."""
    c.rooms[1].sent_at -= timedelta(seconds=seconds)
    if c.rooms[1].check_at is not None:
        c.rooms[1].check_at -= timedelta(seconds=seconds)


c, sent, reads, wall = with_server()
tick(c)
check("an on goes out with no read before or after", (sent, reads), (["on/25"], []))
age(c, 1, 180)
tick(c)
check("the off goes out with no read before it", (sent[-1], reads), ("off/25", []))
past(c, 60)
tick(c)
check("one read a minute after the off confirms it", (reads, c.rooms[1].confirmed), ([1], True))
tick(c)
check("  ...and only one", reads, [1])

c, sent, reads, wall = with_server()
tick(c)
age(c, 1, 180)
wall["drop"] = 1   # the server ignores the off
tick(c)
past(c, 60)
tick(c)
check("an off the server ignored is sent again once", sent, ["on/25", "off/25", "off/25"])
past(c, 60)
tick(c)
check("  ...and checked again", (len(reads), c.rooms[1].confirmed, wall["state"]),
      (2, True, (False, 25.0)))

c, sent, reads, wall = with_server()
tick(c)
age(c, 1, 180)
wall["drop"] = 9   # the server ignores every write
tick(c)
for _ in range(4):
    past(c, 60)
    tick(c)
check("an ignored off: one resend, then it waits for the next command",
      (sent.count("off/25"), len(reads)), (2, 2))

c, sent, reads, wall = with_server()
tick(c)
age(c, 1, 180)
tick(c)
past(c, 60)
tick(c)                        # the check read confirms the off
wall["state"] = (True, 25.0)   # then someone turns it on at the wall
c.rooms[1].phase_started_at = datetime.now()
c.wall_report(1, *wall["state"])
check("after a confirmed off, on at the wall is a person",
      (c.rooms[1].last_sent_phase, c.is_active_for(1)), (None, True))

# --- failed sends back off; a refusing server only gets the closing off -------
fails = {"n": 0}
c_sent = []


async def flaky(room, ctrl):
    c_sent.append(ctrl)
    if fails["n"]:
        fails["n"] -= 1
        raise RuntimeError("HTTP 500")


c = dc.DutyCycleController(send_command=flaky)
c.set_preset(1, "duty_cycle")
read(c, 1, 21.0)
fails["n"] = 1
tick(c)
check("a failed on is not counted as sent", (c_sent, c.rooms[1].last_sent_phase), (["on/25"], None))
tick(c)
check("  ...and isn't retried on the next tick", c_sent, ["on/25"])
c.rooms[1].retry_at = datetime.now() - timedelta(seconds=1)
tick(c)
check("  ...but after the wait", (c_sent, c.rooms[1].last_sent_phase), (["on/25", "on/25"], True))

link = {"up": False}
c_sent.clear()
c = dc.DutyCycleController(send_command=flaky, link_up=lambda: link["up"])
c.set_preset(1, "duty_cycle")
read(c, 1, 21.0)
tick(c)
check("nothing opens while the server refuses us", c_sent, [])
link["up"] = True
tick(c)
link["up"] = False
age(c, 1, 60)
tick(c)
check("  ...a running pulse isn't cut short", c_sent, ["on/25"])
age(c, 1, 180)
fails["n"] = 1
tick(c)
check("  ...the closing off still goes out", c_sent, ["on/25", "off/25"])
tick(c)
check("  ...a failed one waits", c_sent, ["on/25", "off/25"])
c.rooms[1].retry_at = datetime.now() - timedelta(seconds=1)
tick(c)
check("  ...then tries again", (c_sent[-1], c.rooms[1].last_sent_phase), ("off/25", False))
age(c, 1, 7200)
tick(c)
check("  ...and no new pulse opens", c_sent.count("on/25"), 1)


async def stopped():
    c = dc.DutyCycleController(send_command=flaky)
    c.set_preset(1, "duty_cycle")
    read(c, 1, 21.0)
    await c._tick()
    c_sent.clear()
    await c.stop()
    return c_sent

check("stopping mid-pulse sends nothing", asyncio.run(stopped()), [])

# --- RS-485: the ACK confirms, the controller never re-reads or resends ------
def acked_room():
    sent = []

    async def send(room, ctrl):
        sent.append(ctrl)

    c = dc.DutyCycleController(send_command=send, acked=True)
    c.set_preset(1, "duty_cycle")
    c.upsert_current_temp(1, 21.0)
    c.wall_report(1, False, 25.0)
    return c, sent


c, sent = acked_room()
tick(c)
check("RS-485 pulse goes out", sent, ["on/25"])
check("  ...no check read is booked", c.rooms[1].check_at, None)
age(c, 1, 180)
tick(c)
check("RS-485 off goes out", sent[-1], "off/25")
check("  ...no check read after the off either", c.rooms[1].check_at, None)
c.wall_report(1, True, 25.0)
check("a stale on just after the ACKed off is ignored", c.rooms[1].confirmed, False)
past(c, 60)
sent.clear()
c.wall_report(1, True, 25.0)
tick(c)
check("on read later is a person: no resend, the room decides afresh",
      (c.rooms[1].resend, c.rooms[1].paused, c.is_active_for(1)), (False, False, True))

c, sent = acked_room()
tick(c)
past(c, 60)
c.wall_report(1, False, 25.0)
check("off read after an ACKed on is a person: the preset pauses",
      (c.rooms[1].paused, c.has_preset(1)), (True, True))
tick(c)
check("  ...and nothing is resent", sent, ["on/25"])

c_rs = []


async def no_ack(room, ctrl):
    c_rs.append(ctrl)
    raise RuntimeError("no ACK after every try")

c = dc.DutyCycleController(send_command=no_ack, acked=True)
c.set_preset(1, "duty_cycle")
c.upsert_current_temp(1, 21.0)
c.wall_report(1, False, 25.0)
tick(c)
check("a pulse the queue gave up on is not counted sent",
      (c.rooms[1].last_sent_phase, c.rooms[1].retry_at is not None), (None, True))
c.rooms[1].retry_at -= timedelta(seconds=60)
tick(c)
check("  ...and the on is tried again after the wait", c_rs, ["on/25", "on/25"])

c, sent = make()
c.wall_report(1, True, 25.0)
check("no preset: wall changes are the wallpad's business", c.has_preset(1), False)

print()
print("FAILURES: " + (", ".join(failures) if failures else "none"))
sys.exit(1 if failures else 0)
