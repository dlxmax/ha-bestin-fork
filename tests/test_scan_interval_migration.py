"""Offline test: the one-time move of the old 2.0 scan interval default.

A 2.0 entry that stored 30 (the old default, saved along with any option) moves
to 60 on upgrade. Other values, other connection types and entries already
migrated stay as they are, and no other option or data changes.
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


class _Permissive:
    def __getattr__(self, name):
        return _Permissive()

    def __call__(self, *a, **kw):
        return _Permissive()

    def __hash__(self):
        return 0

    def __eq__(self, other):
        return isinstance(other, _Permissive)

    def __iter__(self):
        return iter(())


def _fake(name):
    mod = types.ModuleType(name)
    mod.__getattr__ = lambda attr: _Permissive()
    sys.modules[name] = mod
    return mod


for _name in (
    "aiohttp",
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.climate",
    "homeassistant.components.climate.const",
    "homeassistant.components.fan",
    "homeassistant.config_entries",
    "homeassistant.const",
    "homeassistant.core",
    "homeassistant.exceptions",
    "homeassistant.helpers",
    "homeassistant.helpers.event",
    "homeassistant.helpers.device_registry",
    "homeassistant.helpers.entity_registry",
):
    _fake(_name)


class ClientError(Exception):
    """Stand-in for aiohttp.ClientError."""


sys.modules["aiohttp"].ClientError = ClientError


class ConfigEntryNotReady(Exception):
    """Stand-in for the real HA exception (must be a real class to raise)."""


sys.modules["homeassistant.exceptions"].ConfigEntryNotReady = ConfigEntryNotReady
# @callback must stay identity, otherwise the decorated coroutines vanish.
sys.modules["homeassistant.core"].callback = lambda func: func

pkg = types.ModuleType("bst")
pkg.__path__ = [REPO]
sys.modules["bst"] = pkg
for _name in ("bst.const", "bst.duty_cycle", "bst.hub"):
    _fake(_name)
sys.modules["bst.const"].LOGGER = logging.getLogger("test")
sys.modules["bst.const"].DOMAIN = "bestin"
sys.modules["bst.const"].PLATFORMS = []


def _load(modname, filename):
    spec = importlib.util.spec_from_file_location(modname, f"{REPO}/{filename}")
    # __init__.py would otherwise be treated as a package of its own, making
    # its ``from .hub import ...`` bypass the stubs and load the real hub.
    spec.submodule_search_locations = None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[modname] = mod
    spec.loader.exec_module(mod)
    return mod


ipc = _load("bst.iparkapp_const", "iparkapp_const.py")
errors = _load("bst.errors", "errors.py")
sys.modules["homeassistant.const"].CONF_SCAN_INTERVAL = "scan_interval"
sys.modules["homeassistant.const"].CONF_USERNAME = "username"
sys.modules["bst.const"].CONF_SESSION = "session"
_fake("bst.notify")
entry_mod = _load("bst.entry", "__init__.py")

failures = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        failures.append(name)


def migrate(data, options, minor=1):
    entry = types.SimpleNamespace(version=1, minor_version=minor, data=data, options=options)
    writes = []

    def update(target, **kw):
        writes.append(kw)
        for key, value in kw.items():
            setattr(target, key, value)

    hass = types.SimpleNamespace(
        config_entries=types.SimpleNamespace(async_update_entry=update))
    check("  migration accepted", asyncio.run(entry_mod.async_migrate_entry(hass, entry)), True)
    check("  minor version", entry.minor_version, 2)
    check("  data untouched", entry.data, data)
    return entry.options, len(writes)


V2 = {"session": {"url": "x"}}
check("2.0, stored 30", migrate(V2, {"scan_interval": 30, "car_poll": "fast"}),
      ({"scan_interval": 60, "car_poll": "fast"}, 1))
check("2.0, own value 15", migrate(V2, {"scan_interval": 15})[0], {"scan_interval": 15})
check("2.0, own value 45", migrate(V2, {"scan_interval": 45})[0], {"scan_interval": 45})
check("2.0, never saved", migrate(V2, {})[0], {})
check("2.0, 30 set again after the move", migrate(V2, {"scan_interval": 30}, minor=2),
      ({"scan_interval": 30}, 0))
check("1.0 keeps 30", migrate({"session": {}, "username": "u"}, {"scan_interval": 30})[0],
      {"scan_interval": 30})
check("3.0 keeps 30", migrate({"unite3": {}}, {"scan_interval": 30})[0], {"scan_interval": 30})
check("old iPark app keeps 30 s", migrate({"iparkapp_site": {}}, {"scan_interval": 30})[0],
      {"scan_interval": 30})
check("RS-485", migrate({"host": "h"}, {})[0], {})

print()
print("FAILURES:", failures if failures else "none")
sys.exit(1 if failures else 0)
