"""온도조절기 기기 페이지의 방별 설정 / Per-room settings on the thermostat device page.

방마다 온도계(어느 센서로 제어하고 보여 줄지)와 밸브 열림 시간이 있어요.
값은 항목 옵션에 저장하지만, 바뀌어도 통합을 다시 불러오지 않고 바로
적용해요.
Each room has a thermometer (which sensor it is controlled on and shows)
and a valve open time. The values are saved in the entry's options, but a
change applies at once without reloading the integration.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN, NEW_CLIMATE
from .device import BestinBase
from .hub import BestinHub

# iPark 앱과 1.0 은 temper, 2.0 은 thermostat 이에요 (에어컨은 빼요).
# The iPark app route and 1.0 say temper, 2.0 says thermostat (not aircon).
THERMOSTAT_TYPES = ("temper", "thermostat")


def setup_room_settings(
    hass: HomeAssistant,
    entry: ConfigEntry,
    hub: BestinHub,
    wanted: Callable[[tuple[bool, bool]], bool],
    make: Callable[[Any, BestinHub, ConfigEntry, int, str], Any] | None,
    async_add_entities: Callable[[list], None],
    whole_device: tuple[Callable[[Any, BestinHub, ConfigEntry], Any], ...] = (),
) -> None:
    """온도조절기마다 설정 엔티티 하나 / One setting entity per thermostat.

    ``wanted`` gets the gateway's (thermometer, valve open time) support.
    Thermostats found later arrive through the climate signal.
    ``whole_device`` makes settings that cover every room (the night
    setback): one each, on the same device, added with the first thermostat.
    """
    room_settings = getattr(hub.api, "room_settings", None)
    if not callable(room_settings):
        return
    added: set[str] = set()

    @callback
    def add(devices=None) -> None:
        # 2.0 은 기능 목록을 읽어야 방별 온도조절기인지 알아요.
        # 2.0 knows it has per-room thermostats only after reading features.
        if not wanted(room_settings()):
            return
        if devices is None:
            devices = hub.api.get_devices_from_domain("climate")
        entities = []
        for device in devices:
            info = device.info
            room = str(info.room)
            if info.device_type not in THERMOSTAT_TYPES or not room.isdigit():
                continue
            if device.unique_id in added:
                continue
            if whole_device and not added:
                entities.extend(build(device, hub, entry) for build in whole_device)
            added.add(device.unique_id)
            if make is not None:
                entities.append(
                    make(device, hub, entry, int(room), _room_label(hass, device, room))
                )
        if entities:
            async_add_entities(entities)

    entry.async_on_unload(
        async_dispatcher_connect(hass, hub.async_signal_new_device(NEW_CLIMATE), add)
    )
    add()


def _room_label(hass: HomeAssistant, device: Any, room: str) -> str:
    """방 이름: 사용자가 온도조절기에 붙인 이름, 장치 이름, 없으면 "Room N".
    The room's label: the name the user gave its thermostat, else the
    device's own name, else "Room N"."""
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id("climate", DOMAIN, device.unique_id)
    entry = registry.async_get(entity_id) if entity_id else None
    if entry is not None and entry.name:
        # 온도조절기 이름이 "1. 거실" 처럼 방 번호로 시작하면 번호는 빼요.
        # 설정 이름이 번호를 따로 붙이니까요.
        # A thermostat named with its room number first, like "1. Living
        # room", loses the number here: the setting names add it themselves.
        return re.sub(rf"^{room}\s*[.:)·-]?\s+", "", entry.name) or entry.name
    name = str(device.info.name)
    return name if name and not name.isdigit() else f"Room {room}"


class RoomSetting(BestinBase):
    """온도조절기 기기에 붙는 방별 설정 / A per-room setting on the thermostat
    device."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_should_poll = False
    KEY = ""

    def __init__(
        self, device, hub: BestinHub, entry: ConfigEntry, room: int, label: str
    ) -> None:
        super().__init__(device, hub)
        self.entry = entry
        self.room = room
        self._attr_translation_key = self.KEY
        # 방 번호를 앞에 붙여 기기 페이지에서 방 설정이 번호순으로 모이고,
        # 모든 방 설정(야간 절약)은 그 뒤에 와요.
        # The room number leads, so the device page lists room settings
        # together in room order, with the all-room settings after them.
        self._attr_translation_placeholders = {"num": str(room), "room": label}

    @property
    def unique_id(self) -> str:
        return f"{self._device.unique_id}_{self.KEY}"

    @property
    def device_info(self):
        """온도조절기와 같은 기기 / The same device as the thermostat."""
        return BestinBase(self._device, self.hub).device_info

    @property
    def available(self) -> bool:
        return self.hub.available

    async def async_added_to_hass(self) -> None:
        # 허브가 끊기거나 돌아오면 같이 / Follow the hub going away and back.
        self._device.add_callback(self.async_write_ha_state)

    async def async_will_remove_from_hass(self) -> None:
        self._device.remove_callback(self.async_write_ha_state)

    def save_option(self, key: str, value: Any) -> None:
        """옵션에 저장, 다시 불러오지 않고 / Save to the options without a reload.

        The update listener reloads only when the options differ from what
        was loaded, so record the new options as loaded first.
        """
        options = dict(self.entry.options)
        if value is None:
            options.pop(key, None)
        else:
            options[key] = value
        if options == dict(self.entry.options):
            return
        self.hub.loaded_options = options
        self.hass.config_entries.async_update_entry(self.entry, options=options)


class HeatingSetting(RoomSetting):
    """모든 방에 걸리는 난방 설정 / A heating setting for every room (the
    night setback). It sits on the same device as the thermostats."""

    def __init__(self, device, hub: BestinHub, entry: ConfigEntry) -> None:
        super().__init__(device, hub, entry, 0, "")
        self._attr_translation_placeholders = {}

    @property
    def unique_id(self) -> str:
        return f"{self.hub.hub_id}_{self.KEY}"

    @property
    def setback(self):
        return self.hub.api.duty_cycle.setback

    def set_setback(self, key: str, saved: Any, **change: Any) -> None:
        """제어기에 바로 적용하고 옵션에 저장 / Apply to the controller at
        once and save to the options."""
        self.hub.api.duty_cycle.set_night_setback(**change)
        self.save_option(key, saved)
        self.async_write_ha_state()

    @property
    def upkeep(self):
        return self.hub.api.duty_cycle.upkeep

    def set_upkeep(self, key: str, saved: Any, **change: Any) -> None:
        """바닥 유지 펄스를 바로 적용하고 옵션에 저장 / Apply slab upkeep at
        once and save to the options."""
        self.hub.api.duty_cycle.set_upkeep(**change)
        self.save_option(key, saved)
        self.async_write_ha_state()
