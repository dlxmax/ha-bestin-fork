"""Offline tests for the daily statistics (daily_stats.py).

Electricity per day from the 2.0 server's daily rows, and the heating valve
open time counted from the thermostats' recorded hvac_action (any room
open, overlaps once), both written as running sums.

Run with: uv run python tests/test_daily_stats.py
"""

import asyncio
import importlib.util
import logging
import os
import sys
import types
from datetime import date, datetime, timedelta, timezone

REPO = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "custom_components",
    "bestin",
)
KST = timezone(timedelta(hours=9))
NOW = datetime(2026, 12, 13, 14, 30, tzinfo=KST)

# Stub the few Home Assistant names daily_stats imports.
for name in ("homeassistant", "homeassistant.core", "homeassistant.util"):
    sys.modules[name] = types.ModuleType(name)
sys.modules["homeassistant.core"].HomeAssistant = object
dt = types.ModuleType("homeassistant.util.dt")
dt.now = lambda: NOW


def _start_of_local_day(day=None):
    if day is None:
        day = NOW
    if isinstance(day, datetime):
        day = day.astimezone(KST).date()
    return datetime(day.year, day.month, day.day, tzinfo=KST)


dt.start_of_local_day = _start_of_local_day
dt.utc_from_timestamp = lambda ts: datetime.fromtimestamp(ts, timezone.utc)
sys.modules["homeassistant.util.dt"] = dt
sys.modules["homeassistant.util"].dt = dt

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
const = types.ModuleType("bst.const")
const.DOMAIN = "bestin"
const.LOGGER = logging.getLogger("test")
sys.modules["bst.const"] = const
spec = importlib.util.spec_from_file_location("bst.daily_stats", f"{REPO}/daily_stats.py")
ds = importlib.util.module_from_spec(spec)
sys.modules["bst.daily_stats"] = ds
spec.loader.exec_module(ds)

failures = []


def check(label, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {label}: got {got!r}, want {want!r}")
    if not ok:
        failures.append(label)


def at(h, m=0, day=13):
    return datetime(2026, 12, day, h, m, tzinfo=KST)


# Merging: overlaps count once, touching spans join.
check("overlaps merge", ds.merge([(at(1), at(2)), (at(1, 30), at(3))]), [(at(1), at(3))])
check("touching spans join", ds.merge([(at(1), at(2)), (at(2), at(3))]), [(at(1), at(3))])
check("apart stay apart", len(ds.merge([(at(1), at(2)), (at(4), at(5))])), 2)

# Two rooms, overlapping pulses: the union.
changes = {
    "climate.a": [(at(8), True), (at(8, 3), False), (at(9), True), (at(9, 3), False)],
    "climate.b": [(at(8, 2), True), (at(8, 5), False)],
}
check("union of two rooms", ds.open_intervals(changes, NOW),
      [(at(8), at(8, 5)), (at(9), at(9, 3))])
check("still open runs to now",
      ds.open_intervals({"c": [(at(14, 28), True)]}, NOW), [(at(14, 28), NOW)])
check("repeated open rows don't restart the span",
      ds.open_intervals({"c": [(at(1), True), (at(1, 1), True), (at(1, 3), False)]}, NOW),
      [(at(1), at(1, 3))])

# Minutes per hour, a span across the hour split, the last hour partial.
hours = ds.minutes_per_hour([(at(8, 55), at(9, 5))], at(8), at(9, 30))
check("split across the hour", hours, [(at(8), 5.0), (at(9), 5.0)])
check("empty hours are 0", ds.minutes_per_hour([], at(1), at(3)), [(at(1), 0.0), (at(2), 0.0)])

check("running sums", ds.with_sums([(at(1), 2.0), (at(2), 3.0)], 10.0),
      [(at(1), 2.0, 12.0), (at(2), 3.0, 15.0)])

# Valve open: hvac_action heating, or the phase on (rows from before
# hvac_action was set).
check("heating is open", ds.valve_open({"hvac_action": "heating"}), True)
check("phase on is open", ds.valve_open({"duty_cycle_phase": "on"}), True)
check("idle is shut", ds.valve_open({"hvac_action": "idle", "duty_cycle_phase": "off"}), False)
check("unavailable is shut", ds.valve_open({}), False)
# A pulse whose wall setpoint isn't above the wallpad's reading opens nothing.
check("blocked pulse is shut", ds.valve_open({
    "hvac_action": "heating", "duty_cycle_phase": "on",
    "duty_cycle_wall_setpoint": 23.0, "duty_cycle_wall_setpoint_low": True}), False)
check("pulse with room to open is open", ds.valve_open({
    "hvac_action": "heating", "duty_cycle_phase": "on",
    "duty_cycle_wall_setpoint": 24.0}), True)

# Daily electricity rows: 01 is electricity; bad rows are skipped.
rows = [
    {"ENERGY_YEAR": "2026", "ENERGY_MONTH": "12", "ENERGY_DAY": "13", "ENERGY_USE01": 6.6},
    {"ENERGY_YEAR": "2026", "ENERGY_MONTH": "12", "ENERGY_DAY": "08", "ENERGY_USE01": 7.4},
    {"ENERGY_YEAR": "2026", "ENERGY_MONTH": "11", "ENERGY_DAY": "30", "ENERGY_USE01": 8.2},
    {"ENERGY_MONTH": "12"},
    "junk",
]
days = ds.daily_electricity(rows)
check("daily rows parsed", days,
      {date(2026, 12, 13): 6.6, date(2026, 12, 8): 7.4, date(2026, 11, 30): 8.2})
check("not a list", ds.daily_electricity({"error": 1}), {})

# Writing electricity: one row per day at local midnight, gaps have no row,
# the sum carries on from the row before.
written = []


async def fake_sum_before(hass, stat_id, before, days):
    written.append(("base", stat_id, before, days))
    return 100.0


ds._sum_before = fake_sum_before
ds._write = lambda hass, meta, points: written.append(("write", meta, points))


class FakeHass:
    class config:
        components = {"recorder"}


asyncio.run(ds.async_import_electricity(FakeHass(), days))
base = written[0]
check("base looked up before the first day", (base[2], base[3]), (at(0, day=30).replace(month=11), 62))
meta, points = written[1][1], written[1][2]
check("electricity statistic id", meta["statistic_id"], "bestin:electricity_daily")
check("kWh, energy class", (meta["unit_of_measurement"], meta["unit_class"]), ("kWh", "energy"))
check("one row per day, gap days have none", [p[0] for p in points],
      [at(0, day=30).replace(month=11), at(0, day=8), at(0, day=13)])
check("sums carry on over the gap", [p[2] for p in points], [108.2, 115.6, 122.2])

written.clear()


class NoRecorder:
    class config:
        components = set()


asyncio.run(ds.async_import_electricity(NoRecorder(), days))
check("no recorder: nothing written", written, [])

# Valve open time: the first run writes from the day the valves first opened.
state = {"last": None}


async def fake_last(hass, stat_id):
    return state["last"]


async def fake_changes(self, entity_ids, start):
    state["start"] = start
    return {
        "climate.a": [(start, False), (at(8, day=12), True), (at(8, 3, day=12), False),
                      (at(13), True), (at(13, 3), False)],
        "climate.b": [(start, False), (at(13, 1), True), (at(13, 4), False),
                      (at(14, 28), True)],
    }


async def zero_base(hass, stat_id, before, days):
    written.append(("base", before, days))
    return 0.0 if state["last"] is None else 500.0


ds._last_start = fake_last
ds._sum_before = zero_base
ds.ValveOpenTime._load_changes = fake_changes
fake_recorder = types.ModuleType("homeassistant.components.recorder")
fake_recorder.get_instance = lambda hass: types.SimpleNamespace(keep_days=30)
sys.modules["homeassistant.components"] = types.ModuleType("homeassistant.components")
sys.modules["homeassistant.components.recorder"] = fake_recorder

tracker = ds.ValveOpenTime(FakeHass(), lambda: ["climate.a", "climate.b"])
written.clear()
today = asyncio.run(tracker.async_update())
check("first run reads the whole kept history", state["start"], at(0) - timedelta(days=30))
check("today: 13:00-13:04 plus 14:28 to now", today, 6.0)
points = [w for w in written if w[0] == "write"][0][2]
check("first row is the first valve day's midnight", points[0][0], at(0, day=12))
check("hour rows up to the current hour", points[-1][0], at(14))
check("yesterday's pulse counted", [p for p in points if p[0] == at(8, day=12)][0][1], 3.0)
check("sum at the end", points[-1][2], 9.0)

# A long purge_keep_days: only the hours from the first valve day are counted,
# not every hour kept (100 years of them would block the event loop).
fake_recorder.get_instance = lambda hass: types.SimpleNamespace(keep_days=36500)
real_minutes_per_hour = ds.minutes_per_hour
counted = []


def spy_minutes_per_hour(intervals, start, end):
    counted.append(start)
    # Don't walk 100 years here when the fix is missing.
    return real_minutes_per_hour(intervals, max(start, at(0, day=1)), end)


ds.minutes_per_hour = spy_minutes_per_hour
written.clear()
today = asyncio.run(tracker.async_update())
ds.minutes_per_hour = real_minutes_per_hour
check("long history: hours counted from the first valve day", counted, [at(0, day=12)])
check("  ...same minutes today", today, 6.0)
check("  ...same rows", [w for w in written if w[0] == "write"][0][2] == points, True)

# Later runs: from the hour before midnight, carrying the stored sum.
state["last"] = at(14)
written.clear()
asyncio.run(tracker.async_update())
check("later runs start an hour before midnight", state["start"], at(0) - timedelta(hours=1))
base_call = [w for w in written if w[0] == "base"][0]
check("  ...with the hour before as the base", (base_call[1], base_call[2]), (at(23, day=12), 2))
points = [w for w in written if w[0] == "write"][0][2]
check("  ...and sums on top of it", points[-1][2], 506.0)

# After a long stop: from the last written hour.
state["last"] = at(20, day=10)
asyncio.run(tracker.async_update())
check("after a stop, from the last written hour", state["start"], at(20, day=10))

# No climate entities yet: nothing.
check("no thermostats: no value",
      asyncio.run(ds.ValveOpenTime(FakeHass(), lambda: []).async_update()), None)

if failures:
    print(f"\n{len(failures)} failure(s): {failures}")
    sys.exit(1)
print("\nFAILURES: none")
