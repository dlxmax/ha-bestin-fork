"""Alarm control panel platform for BESTIN (Smart Home 2.0 away mode).

외출방범이에요. 공식 앱처럼 외출 설정만 되고, 해제는 월패드에서 해요.
Away mode (외출방범). As in the official app it can only be armed; disarming
is done at the wallpad.
"""

from __future__ import annotations

from homeassistant.components.alarm_control_panel import (
    DOMAIN as ALARM_DOMAIN,
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, NEW_ALARM
from .device import BestinDevice
from .hub import BestinHub

try:  # HA 2024.11+
    from homeassistant.components.alarm_control_panel import AlarmControlPanelState

    DISARMED = AlarmControlPanelState.DISARMED
    ARMED_AWAY = AlarmControlPanelState.ARMED_AWAY
    ARMED_HOME = AlarmControlPanelState.ARMED_HOME
    ARMING = AlarmControlPanelState.ARMING
    _HAS_ALARM_STATE = True
except ImportError:  # older HA
    from homeassistant.const import (
        STATE_ALARM_ARMED_AWAY as ARMED_AWAY,
        STATE_ALARM_ARMED_HOME as ARMED_HOME,
        STATE_ALARM_ARMING as ARMING,
        STATE_ALARM_DISARMED as DISARMED,
    )

    _HAS_ALARM_STATE = False

# 서버 상태 → HA 상태 / Server state → HA state
SERVER_STATES = {
    "normal": DISARMED,
    "unoccupied": ARMED_AWAY,
    "occupied": ARMED_HOME,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Set up the alarm control panel platform."""
    hub: BestinHub = BestinHub.get_hub(hass, entry)
    hub.entity_groups[ALARM_DOMAIN] = set()

    @callback
    def async_add_alarm(devices=None):
        if devices is None:
            devices = hub.api.get_devices_from_domain(ALARM_DOMAIN)
        entities = [
            BestinAwayMode(device, hub)
            for device in devices
            if device.unique_id not in hub.entity_groups[ALARM_DOMAIN]
        ]
        if entities:
            async_add_entities(entities)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, hub.async_signal_new_device(NEW_ALARM), async_add_alarm
        )
    )
    async_add_alarm()


class BestinAwayMode(BestinDevice, AlarmControlPanelEntity):
    """Away mode: shows the server's state and can arm away."""

    TYPE = ALARM_DOMAIN
    _attr_icon = "mdi:shield-home"
    _attr_supported_features = AlarmControlPanelEntityFeature.ARM_AWAY
    _attr_code_arm_required = False
    _attr_code_format = None

    def __init__(self, device, hub: BestinHub):
        super().__init__(device, hub)
        self._arming = False

    @property
    def alarm_state(self):
        """서버 상태를 HA 상태로 / The server's state as an HA state."""
        if self._arming:
            return ARMING
        return SERVER_STATES.get(self._device_info.state)

    @property
    def extra_state_attributes(self) -> dict:
        """서버가 보낸 그대로 / The state as the server sent it."""
        return {**super().extra_state_attributes, "server_state": self._device_info.state}

    async def async_alarm_arm_away(self, code: str | None = None) -> None:
        """Set away mode, as the app does."""
        self._arming = True
        self.async_write_ha_state()
        try:
            await self.enqueue_command(arm="away")
        finally:
            self._arming = False
            self.async_write_ha_state()
        # 명령을 보냈는데도 해제 상태 그대로면 단지 서버가 적용하지 못한
        # 거예요. Still disarmed after the command means the complex server
        # didn't apply it.
        if self.alarm_state == DISARMED:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="away_arm_failed"
            )

    async def async_alarm_disarm(self, code: str | None = None) -> None:
        """해제는 월패드에서 해요 / Disarming is done at the wallpad."""
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="away_no_remote_disarm"
        )


if not _HAS_ALARM_STATE:
    # 예전 HA 는 alarm_state 를 몰라요 / Older HA reads state, not alarm_state.
    BestinAwayMode.state = property(lambda self: self.alarm_state)
