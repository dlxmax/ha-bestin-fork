"""Offline tests for the duty-cycle restore logic.

Loads the real duty_cycle.py with a stubbed `.const` so no Home Assistant
install is needed.
"""

import asyncio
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
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        failures.append(name)


def make(send=None):
    sent = []

    async def _send(room, ctrl):
        sent.append((room, ctrl))
        if send is not None:
            await send(room, ctrl)

    return dc.DutyCycleController(send_command=_send), sent


# --- restore_room -----------------------------------------------------------
c, _ = make()
check("unknown preset rejected", c.restore_room(3, "banana"), False)
check("  ...creates no room", 3 in c.rooms, False)

c, _ = make()
check("'none' preset not restored", c.restore_room(3, "none"), False)
check("  ...creates no room", 3 in c.rooms, False)

c, _ = make()
check("old eco preset restored", c.restore_room(3, "eco"), True)
check("  ...moves to the duty cycle preset", c.rooms[3].preset, "duty_cycle")
check("  ...at eco's temperature", c.rooms[3].user_setpoint, 20.0)
check("  ...phase unknown (re-asserts)", c.rooms[3].last_sent_phase, None)

# Custom setpoint must survive set_preset's canonical-value reset.
c, _ = make()
c.restore_room(3, "eco", 18.5)
check("custom setpoint wins over canonical", c.rooms[3].user_setpoint, 18.5)

# String room keys (device_info.room is a display string) share one keyspace.
c, _ = make()
c.restore_room("4", "comfort", 21.0)
check("string room key normalised", list(c.rooms.keys()), [4])
check("  ...reachable as int", c.get_room(4).preset, "duty_cycle")

c, _ = make()
check("old vacation preset restored", c.restore_room(5, "vacation"), True)
check("  ...as away at 13", (c.rooms[5].preset, c.rooms[5].user_setpoint), ("away", 13.0))
check("new duty_cycle preset restored", c.restore_room(6, "duty_cycle", 21.5), True)
check("  ...with its setpoint", (c.rooms[6].preset, c.rooms[6].user_setpoint), ("duty_cycle", 21.5))
check("unknown preset not restored", c.restore_room(2, "turbo"), False)

# --- stop() sends nothing ---------------------------------------------------
# A room mid-pulse is left to the wall unit, which heats up to its own
# setpoint; a restart carries on and closes the pulse.
async def stop_sends():
    c, sent = make()
    c.restore_room(3, "eco", 19.0, heating=True)
    c.rooms[3].last_sent_phase = True
    await c.stop()          # never started
    return sent


check("stop() sends nothing, even mid-pulse", asyncio.run(stop_sends()), [])

# --- v1.4.15: the tick loop sleeps while no room is duty-cycled -------------
class _Hass:
    def __init__(self, loop):
        self.loop = loop


async def idle_loop():
    c, sent = make()
    ticks = []
    orig = c._tick

    async def counting_tick():
        ticks.append(1)
        await orig()

    c._tick = counting_tick
    dc.TICK_INTERVAL_S = 0.05
    c.upsert_current_temp(1, 20.0)       # a room on 'none' preset
    c.wall_report(1, False, 24.0)
    c.start(_Hass(asyncio.get_running_loop()))
    await asyncio.sleep(0.5)
    idle = len(ticks)
    c.set_preset(1, "comfort")           # wakes the loop, ticks resume
    await asyncio.sleep(0.5)
    active = len(ticks) - idle
    await c.stop()
    return idle, active, sent


idle, active, sent = asyncio.run(idle_loop())
check("idle loop ticks once then sleeps", idle, 1)
check("  ...preset change resumes ticking", active > 3, True)
check("  ...and sends the ON pulse", sent[:1], [(1, "on/24")])

# --- a restart carries on the last pulse and its rest -----------------------
from datetime import datetime, timedelta

NOW = datetime.now()


def restarted(ago_s, heating=True):
    c, sent = make()
    c.upsert_current_temp(1, 20.0)
    c.wall_report(1, False, 24.0)
    at = None if ago_s is None else NOW - timedelta(seconds=ago_s)
    c.restore_room(1, "duty_cycle", 22.0, heating=heating, pulse_at=at)
    return c, sent


c, sent = restarted(240)
check("pulse 4 min ago: resting", c.rooms[1].last_sent_phase, False)
asyncio.run(c._tick())
check("  ...no pulse on the first tick", sent, [])
check("  ...rest counted from the pulse's end",
      round((c.rooms[1].phase_started_at - NOW).total_seconds()),
      c.pulse_for(1) - 240)

c, sent = restarted(None)
asyncio.run(c._tick())
check("nothing saved: pulses at once, as before", sent, [(1, "on/24")])

c, sent = restarted(60)
check("restart mid-pulse: carries on the pulse", c.rooms[1].last_sent_phase, True)
asyncio.run(c._tick())
check("  ...without sending again", sent, [])

c, sent = restarted(4 * 3600)
asyncio.run(c._tick())
check("rest long over: pulses at once", sent, [(1, "on/24")])

c, sent = restarted(240)
c.wall_report(1, False, 22.0)
check("wallpad agrees: kept", (c.rooms[1].last_sent_phase, c.rooms[1].sent), (False, (False, 22.0)))
asyncio.run(c._tick())
check("  ...still resting", sent, [])

c, sent = restarted(240)
c.wall_report(1, True, 22.0)
check("wallpad disagrees: decide afresh", c.rooms[1].last_sent_phase, None)
asyncio.run(c._tick())
check("  ...which pulses", sent, [(1, "on/22")])

c, sent = restarted(240, heating=False)
check("a room that was off ignores the pulse time",
      (c.rooms[1].paused, c.rooms[1].last_sent_phase), (True, None))

c, sent = restarted(None)
asyncio.run(c._tick())
check("a pulse records when it opened", c.rooms[1].pulse_at is not None, True)

c, sent = restarted(-600)
check("a pulse time in the future is ignored", c.rooms[1].last_sent_phase, None)

print()
print("FAILURES:", failures if failures else "none")
sys.exit(1 if failures else 0)
