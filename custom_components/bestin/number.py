"""Number platform for BESTIN: each room's valve open time, the night
setback's pulses an hour, slab upkeep, the boost length and the minimum rest.

듀티 사이클이 한 번 펄스할 때 밸브를 여는 시간이에요. 온도조절기 기기
페이지에 있고, 바꾸면 다음 틱부터 (지금 열려 있는 펄스에도) 바로 적용돼요.
How long the duty cycle holds a room's valve open on each pulse. It is on
the thermostat device page, and a change applies at once, to a pulse
already running too.
"""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .duty_cycle import (
    BOOST_MIN_RANGE,
    MIN_REST_RANGE,
    PULSE_MIN_RANGE,
    SETBACK_PULSES_RANGE,
    UPKEEP_CEILING_RANGE,
    UPKEEP_MIN_RANGE,
)
from .hub import BestinHub
from .iparkapp_const import (
    CONF_BOOST_MINUTES,
    CONF_DUTY_MIN_REST,
    CONF_NIGHT_SETBACK_PULSES,
    CONF_SLAB_UPKEEP_CEILING,
    CONF_SLAB_UPKEEP_MINUTES,
    valve_open_key,
)
from .room_settings import HeatingSetting, RoomSetting, setup_room_settings


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Setup number platform."""
    hub: BestinHub = BestinHub.get_hub(hass, entry)
    setup_room_settings(
        hass, entry, hub,
        lambda support: support[1], ValveOpenTime, async_add_entities,
        whole_device=(
            NightSetbackPulses, SlabUpkeepMinutes, SlabUpkeepCeiling, BoostMinutes,
            MinimumRest,
        ),
    )
    return True


class ValveOpenTime(RoomSetting, NumberEntity):
    """방의 밸브 열림 시간 (분) / A room's valve open time in minutes."""

    KEY = "valve_open_time"
    _attr_native_min_value = float(PULSE_MIN_RANGE[0])
    _attr_native_max_value = float(PULSE_MIN_RANGE[1])
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self) -> float:
        return self.hub.api.duty_cycle.pulse_for(self.room) / 60

    async def async_set_native_value(self, value: float) -> None:
        self.hub.api.duty_cycle.set_valve_open_minutes(self.room, value)
        self.save_option(valve_open_key(self.room), value)
        self.async_write_ha_state()


class NightSetbackPulses(HeatingSetting, NumberEntity):
    """야간 setback 동안 방마다 시간당 최대 펄스 / The most pulses an hour
    each duty-cycle room gets during the night setback."""

    KEY = "night_setback_pulses"
    _attr_native_min_value = SETBACK_PULSES_RANGE[0]
    _attr_native_max_value = SETBACK_PULSES_RANGE[1]
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = "/h"
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self) -> float:
        return self.setback.pulses_per_hour

    async def async_set_native_value(self, value: float) -> None:
        self.set_setback(CONF_NIGHT_SETBACK_PULSES, value, pulses_per_hour=value)


class SlabUpkeepMinutes(HeatingSetting, NumberEntity):
    """바닥 유지 펄스 간격 (분, 0 = 끔) / Slab upkeep: the longest time
    between pulses for a duty-cycle room, even above target (0 = off)."""

    KEY = "slab_upkeep_minutes"
    _attr_native_min_value = UPKEEP_MIN_RANGE[0]
    _attr_native_max_value = UPKEEP_MIN_RANGE[1]
    _attr_native_step = 5
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self) -> float:
        return self.upkeep.minutes

    async def async_set_native_value(self, value: float) -> None:
        self.set_upkeep(CONF_SLAB_UPKEEP_MINUTES, value, minutes=value)


class SlabUpkeepCeiling(HeatingSetting, NumberEntity):
    """이만큼 목표보다 따뜻하면 유지 펄스를 멈춰요 / Slab upkeep stops when
    a room is more than this above its target."""

    KEY = "slab_upkeep_ceiling"
    _attr_native_min_value = UPKEEP_CEILING_RANGE[0]
    _attr_native_max_value = UPKEEP_CEILING_RANGE[1]
    _attr_native_step = 0.1
    _attr_native_unit_of_measurement = "°C"
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self) -> float:
        return self.upkeep.ceiling_c

    async def async_set_native_value(self, value: float) -> None:
        self.set_upkeep(CONF_SLAB_UPKEEP_CEILING, value, ceiling_c=value)


class BoostMinutes(HeatingSetting, NumberEntity):
    """부스트 길이 (분) / How long a room's Boost switch runs, in minutes.
    다음 부스트부터 적용돼요 / Applies to the next boost."""

    KEY = "boost_minutes"
    _attr_native_min_value = BOOST_MIN_RANGE[0]
    _attr_native_max_value = BOOST_MIN_RANGE[1]
    _attr_native_step = 5
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self) -> float:
        return self.hub.api.duty_cycle.boost_minutes

    async def async_set_native_value(self, value: float) -> None:
        self.hub.api.duty_cycle.set_boost_minutes(value)
        self.save_option(CONF_BOOST_MINUTES, value)
        self.async_write_ha_state()


class MinimumRest(HeatingSetting, NumberEntity):
    """듀티 사이클 프리셋의 최소 휴지 (분) / The Duty cycle preset's shortest
    rest between pulses, in minutes. Away and Frost keep their own."""

    KEY = "duty_min_rest"
    _attr_native_min_value = MIN_REST_RANGE[0]
    _attr_native_max_value = MIN_REST_RANGE[1]
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self) -> float:
        return self.hub.api.duty_cycle.min_rest_minutes

    async def async_set_native_value(self, value: float) -> None:
        self.hub.api.duty_cycle.set_min_rest_minutes(value)
        self.save_option(CONF_DUTY_MIN_REST, value)
        self.async_write_ha_state()
