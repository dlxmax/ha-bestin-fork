"""Event platform for BESTIN.

차량 입출차 (스마트홈 2.0): 단지 서버에 새 기록이 생길 때마다 이벤트를 하나씩
내요. 이벤트 종류는 공식 앱의 표와 같아요 (입차, 출차, 주차). 기록마다
bestin_car 버스 이벤트도 내서 로그북에 차량 번호와 서버 시각이 남아요.
Car entries (Smart Home 2.0): one event per new record on the complex
server. The event types follow the official app's table (entered, exited,
parked). Each record also fires a bestin_car bus event, so the logbook
shows the plate and the server's time.
"""

from __future__ import annotations

from homeassistant.components.event import (
    DOMAIN as EVENT_DOMAIN,
    EventEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import EVENT_BESTIN_CAR, NEW_EVENT, V2_CAR_EVENTS
from .device import BestinDevice
from .hub import BestinHub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> bool:
    """Setup event platform."""
    hub: BestinHub = BestinHub.get_hub(hass, entry)
    hub.entity_groups[EVENT_DOMAIN] = set()

    @callback
    def async_add_event(devices=None):
        if devices is None:
            devices = hub.api.get_devices_from_domain(EVENT_DOMAIN)

        entities = [
            BestinCarEvent(device, hub)
            for device in devices
            if device.unique_id not in hub.entity_groups[EVENT_DOMAIN]
        ]

        if entities:
            async_add_entities(entities)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, hub.async_signal_new_device(NEW_EVENT), async_add_event
        )
    )
    async_add_event()


class BestinCarEvent(BestinDevice, EventEntity):
    """A car entered, exited or parked."""

    TYPE = EVENT_DOMAIN

    _attr_icon = "mdi:car"
    _attr_event_types = list(V2_CAR_EVENTS.values())

    def __init__(self, device, hub: BestinHub):
        """Initialize the event entity."""
        super().__init__(device, hub)
        # 기기 이름 ("BESTIN Parking") 을 그대로 써요. / Takes the device's name.
        self._attr_name = None

    async def async_added_to_hass(self):
        """Fire whatever arrived before the entity was added."""
        await super().async_added_to_hass()
        self.async_update_callback()

    @callback
    def async_update_callback(self):
        """Fire one event per queued record, oldest first."""
        queue = getattr(self.hub.api, "car_queue", None)
        while queue:
            record = queue.popleft()
            data = {
                "plate": record.get("plate"),
                "location": record.get("location"),
                "time": record.get("time"),
            }
            self._trigger_event(record["event"], data)
            self.async_write_ha_state()
            # entity_id 는 일부러 빼요. 넣으면 번호판 줄이 엔티티에 묶여서,
            # recorder 에서 엔티티를 빼면 그 줄도 함께 사라져요. 기기만 적어도
            # 번호판 줄은 기기 페이지에 남아요.
            # Deliberately no entity_id: it would tie the plate row to the
            # entity, and excluding the entity from the recorder (to drop its
            # bare "entered" and restart "unavailable" rows) would drop the
            # plate row too. Naming the device keeps it on the device page.
            self.hass.bus.async_fire(
                EVENT_BESTIN_CAR,
                {
                    "device_id": self.device_entry.id if self.device_entry else None,
                    "event_type": record["event"],
                    **data,
                },
            )
