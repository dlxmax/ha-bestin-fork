"""난방 밸브 열린 시간 센서 / The heating valve open time sensor.

난방 기기 페이지의 "오늘 밸브 열린 시간" 이에요. 세는 일은
daily_stats.ValveOpenTime 이 해요.
"Valve open today" on the heating device page; the counting is
daily_stats.ValveOpenTime.
"""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfTime
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started

from .const import DOMAIN, LOGGER
from .daily_stats import ValveOpenTime, room_valve_stat_id
from .room_settings import HeatingSetting, RoomSetting

# 밸브 열린 시간을 다시 세는 간격 / How often the valve open time is recounted.
VALVE_TIME_INTERVAL = timedelta(minutes=5)
# 방 듀티 센서를 다시 쓰는 간격 / How often the room duty sensor is checked.
DUTY_INTERVAL = timedelta(minutes=1)


class _ValveCounter:
    """기록에서 밸브 열린 시간을 세는 공통 부분 / Shared recount from the
    recorder, every VALVE_TIME_INTERVAL and once HA has started.

    엔티티 클래스가 직접 속성을 정하고 async_added_to_hass 에서 불러요
    (RoomSetting 이 super() 를 부르지 않아서요).
    The entity classes set their own attributes and call this from
    async_added_to_hass (RoomSetting does not call super()).
    """

    def _make_tracker(self) -> ValveOpenTime:
        raise NotImplementedError

    def _start_counting(self) -> None:
        self._tracker = self._make_tracker()

        async def _refresh(_now=None) -> None:
            try:
                value = await self._tracker.async_update()
            except Exception as ex:  # noqa: BLE001
                LOGGER.warning("Could not count heating valve open time: %s", ex)
                return
            if value is not None:
                self._attr_native_value = value
                self.async_write_ha_state()

        self.async_on_remove(
            async_track_time_interval(self.hass, _refresh, VALVE_TIME_INTERVAL)
        )
        # 기록기가 준비된 뒤에 / Once HA (and the recorder) has started.
        self.async_on_remove(async_at_started(self.hass, _refresh))


class HeatingValveOpenToday(HeatingSetting, SensorEntity, _ValveCounter):
    """오늘 난방 밸브가 열린 시간 / How long any heating valve was open today.

    난방 기기 페이지에 있어요. 5분마다 기록에서 다시 세고, 시간마다의 값을
    장기 통계 bestin:heating_valve_open 에 써요 (대시보드의 날별 막대).
    On the heating device page. Recounted from the recorder every 5 min;
    the hourly figures also go to the long-term statistic
    bestin:heating_valve_open, for daily bars on a dashboard.
    """

    KEY = "heating_valve_open_today"
    _attr_entity_category = None
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:valve-open"
    _attr_native_value = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._start_counting()

    def _climate_ids(self) -> list[str]:
        registry = er.async_get(self.hass)
        return [
            ent.entity_id
            for ent in er.async_entries_for_config_entry(registry, self.entry.entry_id)
            if ent.domain == "climate"
        ]

    def _make_tracker(self) -> ValveOpenTime:
        return ValveOpenTime(self.hass, self._climate_ids)


class RoomValveOpenToday(RoomSetting, SensorEntity, _ValveCounter):
    """오늘 이 방 밸브가 열린 시간 / How long this room's valve was open today.

    집 전체 값과 같은 방식이고, 장기 통계는 bestin:heating_valve_open_room_N
    이에요. Counted the same way as the whole-flat figure; the long-term
    statistic is bestin:heating_valve_open_room_N.
    """

    KEY = "valve_open_today"
    _attr_entity_category = None
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:valve-open"
    _attr_native_value = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._start_counting()

    def _climate_ids(self) -> list[str]:
        entity_id = er.async_get(self.hass).async_get_entity_id(
            "climate", DOMAIN, self._device.unique_id
        )
        return [entity_id] if entity_id else []

    def _make_tracker(self) -> ValveOpenTime:
        return ValveOpenTime(
            self.hass, self._climate_ids, room_valve_stat_id(self.room),
            f"BESTIN room {self.room} valve open time",
        )


class RoomDuty(RoomSetting, SensorEntity):
    """이 방의 듀티 (%) / This room's duty, in percent.

    제어기가 지금 원하는 밸브 열림 비율이에요 (부스트 중엔 100). 월패드가 방을
    돌리면 (프리셋 'none') 사용 불가로 보이고, 꺼서 쉬는 중엔 0 이에요.
    The share of time the controller wants the valve open right now (100
    while boosting). Unavailable while the wallpad runs the room (preset
    'none'); 0 while it is off and paused.
    """

    KEY = "duty"
    _attr_entity_category = None
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:percent-circle-outline"

    @property
    def available(self) -> bool:
        # No duty to show while the wallpad runs the room ("unknown" read as a fault).
        return super().available and self.hub.api.duty_cycle.has_preset(self.room)

    @property
    def native_value(self) -> float | None:
        controller = self.hub.api.duty_cycle
        if not controller.has_preset(self.room):
            return None
        if not controller.is_active_for(self.room):
            return 0.0
        st = controller.get_room(self.room)
        return round(st.target_duty_pct, 1) if st is not None else None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # 듀티는 틱마다 (30초) 바뀌어서, 1분마다 바뀌었으면 써요.
        # Duty moves every tick (30 s); write it each minute when it changed.
        last = [self.native_value]

        @callback
        def _poll(_now=None) -> None:
            value = self.native_value
            if value != last[0]:
                last[0] = value
                self.async_write_ha_state()

        self.async_on_remove(
            async_track_time_interval(self.hass, _poll, DUTY_INTERVAL)
        )
