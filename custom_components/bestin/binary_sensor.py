"""BESTIN 바이너리 센서 플랫폼 — Binary sensor platform for BESTIN.

iPark 앱과 클라우드 1.0 의 도어락, iPark 앱의 외출 모드처럼 상태만 보여 주는
장치를 위한 플랫폼이에요. RS-485 도어락은 ``switch``, 2.0 은 ``lock`` 과
``alarm_control_panel`` 이에요.

Used for read-only state devices: the door lock on the iPark app and cloud 1.0,
and away mode on the iPark app. The RS-485 door lock is a ``switch``; 2.0 uses
``lock`` and ``alarm_control_panel``.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    DOMAIN as BINARY_SENSOR_DOMAIN,
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import NEW_BINARY_SENSOR
from .device import BestinDevice
from .hub import BestinHub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Set up the binary_sensor platform for BESTIN."""
    hub: BestinHub = BestinHub.get_hub(hass, entry)
    hub.entity_groups[BINARY_SENSOR_DOMAIN] = set()

    @callback
    def async_add_binary_sensor(devices: list | None = None) -> None:
        if devices is None:
            devices = hub.api.get_devices_from_domain(BINARY_SENSOR_DOMAIN)

        entities = [
            BestinBinarySensor(device, hub)
            for device in devices
            if device.unique_id not in hub.entity_groups[BINARY_SENSOR_DOMAIN]
        ]
        if entities:
            async_add_entities(entities)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass,
            hub.async_signal_new_device(NEW_BINARY_SENSOR),
            async_add_binary_sensor,
        )
    )
    async_add_binary_sensor()


class BestinBinarySensor(BestinDevice, BinarySensorEntity):
    """BESTIN 도어락 등 읽기 전용 상태 장치 — Read-only BESTIN device entity."""

    TYPE = BINARY_SENSOR_DOMAIN

    def __init__(self, device: Any, hub: BestinHub) -> None:
        super().__init__(device, hub)
        device_type = (device.info.device_type or "").split(":", 1)[0]
        # 도어락은 LOCK device_class 를 사용합니다 (HA 규약: True = 해제)
        # Doorlocks use the LOCK device class. HA convention: True = unlocked,
        # False = locked. Our wallpad reports ``True`` when unlocked, so the
        # mapping is direct.
        # 표시명("Door Lock" / "Away Mode")은 BestinDevice.__init__ 이
        # MAIN_DEVICES 유형에 대해 공통으로 붙여 줍니다 (v1.4.11).
        # Entity names ("Door Lock" / "Away Mode") come from
        # BestinDevice.__init__, which applies the friendly type label to all
        # MAIN_DEVICES types since v1.4.11.
        # A cut-off unit's overload error is a "problem" binary sensor.
        if device.info.device_type == "cutoff:overload":
            self._attr_device_class = BinarySensorDeviceClass.PROBLEM
        if device_type == "doorlock":
            # HA 규약: True = 해제, False = 잠김. 월패드도 해제 시 True 를
            # 보고하므로 그대로 매핑됩니다.
            # HA convention: True = unlocked, False = locked. Our wallpad
            # reports ``True`` when unlocked, so the mapping is direct.
            self._attr_device_class = BinarySensorDeviceClass.LOCK
        # 외출(away) 모드 — iparkapp. True = 외출(무장),
        # False = 재실(해제). 딱 맞는 device_class 가 없어 미설정 상태로 두면
        # HA 가 일반 on/off 바이너리 센서로 렌더링합니다.
        # Away mode, iparkapp. True = armed (unoccupied), False =
        # disarmed (normal). No HA device_class fits, so leaving it unset
        # renders a generic on/off binary sensor.

    @property
    def entity_registry_enabled_default(self) -> bool:
        """차단 장치의 mode 와 cutvalue 는 뜻을 확인하지 못해 기본으로 꺼 둡니다.

        Off by default for a cut-off unit's mode and cutvalue: their meaning is not confirmed.
        """
        return self._device_info.device_type not in ("cutoff:mode", "cutoff:cutvalue")

    @property
    def is_on(self) -> bool | None:
        """Return True when the underlying state is truthy."""
        state = self._device_info.state
        if state is None:
            # 모르는 상태 (예: 도어락 "ing") 는 알 수 없음으로 보여요.
            # An unknown state (such as doorlock "ing") shows as unknown.
            return None
        if isinstance(state, dict):
            # 일부 게이트웨이는 dict 로 상태를 보냅니다 — some gateways wrap state.
            return bool(state.get("state") or state.get("value") or state.get("is_on"))
        return bool(state)
