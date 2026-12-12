"""Lock platform for BESTIN (Smart Home 2.0 door lock).

공식 앱처럼 잠그기만 돼요. 단지 서버는 원격으로 열 수 없어요.
Lock only, as in the official app: the complex server can't open the door
remotely.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.lock import DOMAIN as LOCK_DOMAIN, LockEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, NEW_LOCK
from .device import BestinDevice
from .hub import BestinHub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Set up the lock platform."""
    hub: BestinHub = BestinHub.get_hub(hass, entry)
    hub.entity_groups[LOCK_DOMAIN] = set()

    @callback
    def async_add_lock(devices=None):
        if devices is None:
            devices = hub.api.get_devices_from_domain(LOCK_DOMAIN)
        entities = [
            BestinLock(device, hub)
            for device in devices
            if device.unique_id not in hub.entity_groups[LOCK_DOMAIN]
        ]
        if entities:
            async_add_entities(entities)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, hub.async_signal_new_device(NEW_LOCK), async_add_lock
        )
    )
    async_add_lock()


class BestinLock(BestinDevice, LockEntity):
    """The door lock: shows the server's status and can lock it."""

    TYPE = LOCK_DOMAIN

    def __init__(self, device, hub: BestinHub):
        super().__init__(device, hub)
        self._attr_is_locking = False

    @property
    def is_locked(self) -> bool | None:
        """서버 상태: True 는 열림이에요 / The server's state: True means open."""
        state = self._device_info.state
        return None if state is None else not state

    async def async_lock(self, **kwargs: Any) -> None:
        """Lock the door, as the app does."""
        self._attr_is_locking = True
        self.async_write_ha_state()
        try:
            await self.enqueue_command(lock=True)
        finally:
            self._attr_is_locking = False
            self.async_write_ha_state()
        # 명령을 보냈는데도 여전히 열려 있으면 단지 서버가 도어락에 닿지 못한
        # 거예요 (가스 밸브처럼). 사용자에게 알려 줘요.
        # Still unlocked after the command means the complex server couldn't
        # reach the lock (like the gas valve). Tell the user.
        if self.is_locked is False:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="doorlock_lock_failed"
            )

    async def async_unlock(self, **kwargs: Any) -> None:
        """단지 서버는 열 수 없어요 / The complex server can't unlock."""
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="doorlock_no_remote_unlock"
        )
