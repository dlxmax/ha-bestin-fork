"""Offline tests for the pulse order option (rooms pulse back to back).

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


def make(pulse_min=2, order=None):
    sent = []

    async def send(room, ctrl):
        sent.append((room, ctrl))

    return dc.DutyCycleController(send_command=send, pulse_min=pulse_min, pulse_order=order), sent


def age(c, room, seconds):
    """Pretend the current phase started `seconds` ago."""
    c.rooms[room].phase_started_at = datetime.now() - timedelta(seconds=seconds)


def tick(c):
    asyncio.run(c._tick())


def heat(c, *rooms, temp=21.0):
    for r in rooms:
        c.set_preset(r, "duty_cycle")
        c.upsert_current_temp(r, temp)
        c.wall_report(r, False, 25.0)   # the wall setpoint pulses carry


def ons(sent):
    return [r for r, ctrl in sent if ctrl.startswith("on/")]


def offs(sent):
    return [r for r, ctrl in sent if ctrl.startswith("off/")]


# --- parsing the option -----------------------------------------------------
P = dc.DutyCycleController._parse_order
check("plain order", P("5,3,4,2,1"), [5, 3, 4, 2, 1])
check("spaces, junk and repeats dropped", P(" 5 3, x,5,1 "), [5, 3, 1])
check("empty means no order", P(None), [])

# --- without an order nothing changes ---------------------------------------
c, sent = make()
heat(c, 1, 5)
tick(c)
age(c, 1, 120); age(c, 5, 120)
tick(c)
sent.clear()
age(c, 1, 900); age(c, 5, 900)
tick(c)
check("no order: both due rooms open together", sorted(ons(sent)), [1, 5])

# --- with an order ----------------------------------------------------------
c, sent = make(order="5,3,1")
heat(c, 1, 5)
tick(c)
check("a fresh preset still decides at once", sorted(ons(sent)), [1, 5])
age(c, 1, 120); age(c, 5, 120)
tick(c)
check("both close after the pulse", sorted(offs(sent)), [1, 5])
sent.clear()

age(c, 1, 900); age(c, 5, 450)   # room 1 due, room 5 half rested
tick(c)
check("chain opens the first listed room only", ons(sent), [5])
check("  ...room 1 waits its turn", c.rooms[1].last_sent_phase, False)
sent.clear()
age(c, 5, 60)
tick(c)
check("nothing new while a listed room pulses", sent, [])
age(c, 5, 120)
tick(c)
check("room 5 closes and room 1 opens in the same tick", sent[0][0], 5)
check("  ...then room 1", ons(sent), [1])
sent.clear()
age(c, 1, 120)
tick(c)
check("room 1 closes, chain done", (offs(sent), ons(sent)), ([1], []))
sent.clear()

# in step now: both rested the same, the chain repeats in order
age(c, 5, 1020); age(c, 1, 900)
tick(c)
check("in step: room 5 first again", ons(sent), [5])
sent.clear()

# --- a room under half its rest waits for the next chain --------------------
c, sent = make(order="5,1")
heat(c, 1, 5)
tick(c); age(c, 1, 120); age(c, 5, 120); tick(c); sent.clear()
age(c, 1, 900); age(c, 5, 300)
tick(c)
check("room 5 at a third of its rest is left out", ons(sent), [1])
check("  ...chain is empty after room 1", c._chain, [])

# --- a room at target is skipped --------------------------------------------
c, sent = make(order="5,1")
heat(c, 1, 5)
tick(c); age(c, 1, 120); age(c, 5, 120); tick(c); sent.clear()
c.upsert_current_temp(5, 22.0)
age(c, 1, 900); age(c, 5, 900)
tick(c)
check("warm room 5 skipped, room 1 opens", ons(sent), [1])

# --- an unlisted room keeps its own timer -----------------------------------
c, sent = make(order="5")
heat(c, 1, 5)
tick(c); age(c, 1, 120); age(c, 5, 120); tick(c); sent.clear()
age(c, 1, 900); age(c, 5, 900)
tick(c)
check("unlisted room 1 opens alongside chained room 5", sorted(ons(sent)), [1, 5])

# --- per-room pulse lengths -------------------------------------------------
def make_rooms(per_room, order=None):
    sent = []

    async def send(room, ctrl):
        sent.append((room, ctrl))

    return dc.DutyCycleController(
        send_command=send, pulse_min=2, pulse_order=order, room_pulse_min=per_room,
    ), sent


c, sent = make_rooms({1: 3, 5: None, 2: ""})
check("room 1 gets its own 3 min", c.pulse_for(1), 180)
check("empty room fields use the shared pulse", (c.pulse_for(5), c.pulse_for(2)), (120, 120))
heat(c, 1, 5)
tick(c); sent.clear()
age(c, 1, 150); age(c, 5, 150)
tick(c)
check("at 2.5 min only the 2 min room has closed", offs(sent), [5])
age(c, 1, 180)
tick(c)
check("room 1 closes after its 3 min", offs(sent), [5, 1])
check("telemetry shows the room's pulse", c.telemetry(1)["duty_cycle_valve_open_s"], 180)
check("rest uses the room's pulse", c.rest_s(dc.PRESET_PROFILES["duty_cycle"], 10.0, 1), 1620.0)

c, sent = make_rooms({1: 3}, order="5,1")
heat(c, 1, 5)
tick(c); age(c, 1, 180); age(c, 5, 120); tick(c); sent.clear()
age(c, 1, 900); age(c, 5, 900)
tick(c)
age(c, 5, 120)
tick(c)
check("chain hands over after room 5's 2 min", ons(sent), [5, 1])
sent.clear()
age(c, 1, 150)
tick(c)
check("room 1 still open at 2.5 min in the chain", sent, [])

# --- valve open time from the device page --------------------------------
changed = []
c, sent = make()
c._on_state_change = lambda room, st: changed.append(room)
c.set_preset(1, "duty_cycle")
changed.clear()
c.set_valve_open_minutes(1, 2.5)
check("device page sets a room's valve open time", c.pulse_for(1), 150)
check("  ...and the entity hears of it", changed, [1])
check("  ...telemetry follows", c.telemetry(1)["duty_cycle_valve_open_s"], 150)
c.set_valve_open_minutes(2, 99)
check("  ...clamped to the range", c.pulse_for(2), 1800)
check("  ...other rooms keep the default", c.pulse_for(3), c.pulse_s)
c.upsert_current_temp(1, 21.0)
c.wall_report(1, False, 25.0)
tick(c)
sent.clear()
c.set_valve_open_minutes(1, 2.0)
age(c, 1, 125)
tick(c)
check("a shorter time ends a running pulse", sent, [(1, "off/25")])

# --- presets -------------------------------------------------------------
check("duty-cycle rooms list four presets", dc.PRESET_MODES_DUTY,
      ("none", "duty_cycle", "away", "frost"))
check("thermostats without a duty cycle keep the old list", "eco" in dc.PRESET_MODES_DEFAULT, True)
check("an old preset still has its temperature", dc.preset_setpoint("sleep"), 17.0)
check("a new preset has its temperature", dc.preset_setpoint("duty_cycle"), 22.0)
check("an unknown preset has none", dc.preset_setpoint("turbo"), None)
c, _ = make()
c.set_preset(4, "sleep")
check("an old preset picked moves to the duty cycle at its temperature",
      (c.rooms[4].preset, c.rooms[4].user_setpoint), ("duty_cycle", 17.0))
c.set_preset(4, "vacation")
check("  ...vacation moves to away at 13",
      (c.rooms[4].preset, c.rooms[4].user_setpoint), ("away", 13.0))
c.upsert_current_temp(4, 12.0)
c.wall_report(4, True, 13.0)
c.rooms[4].sent = (True, 13.0)
c.wall_report(4, True, 18.0)
check("a wall change ends away", c.rooms[4].preset, "none")

# --- set from the heating device page --------------------------------------
c, _ = make(order="5,3,4")
c._chain = [3, 4]
c.set_pulse_order("4, 2,x,4")
check("device page: order parsed", c.pulse_order, [4, 2])
check("device page: chain keeps only listed rooms", c._chain, [4])
c.set_pulse_order("")
check("device page: empty clears the order", c.pulse_order, [])
check("device page: empty clears the chain", c._chain, [])

print()
if failures:
    print(f"{len(failures)} FAILED")
    sys.exit(1)
print("all passed")
