"""Logbook rows for BESTIN car entries.

이벤트 엔티티의 상태만으로는 '입차'밖에 알 수 없어요. 어느 차가 언제 들어왔는지
보이도록 bestin_car 버스 이벤트로 설명해요. 시각은 단지 서버의 기록 시각이에요.
An event entity's state alone only says "entered". The bestin_car bus event
describes which car and when; the time is the complex server's record time,
since HA stamps the row with the moment it was read.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from homeassistant.components.logbook import (
    LOGBOOK_ENTRY_ENTITY_ID,
    LOGBOOK_ENTRY_ICON,
    LOGBOOK_ENTRY_MESSAGE,
    LOGBOOK_ENTRY_NAME,
)
from homeassistant.core import Event, HomeAssistant, callback

from .const import DOMAIN, EVENT_BESTIN_CAR

ICONS = {
    "entered": "mdi:car-arrow-right",
    "exited": "mdi:car-arrow-left",
    "parked": "mdi:car-brake-parking",
}


def server_time_label(value) -> str | None:
    """서버 시각을 'MM-DD HH:MM' 으로 / The server time as 'MM-DD HH:MM'."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)).strftime("%m-%d %H:%M")
    except ValueError:
        return str(value)


def car_message(data: dict) -> str:
    """'12가3456 entered at 정문 (12-11 23:22)'."""
    message = f"{data.get('plate') or 'Car'} {data.get('event_type') or 'moved'}"
    if location := data.get("location"):
        message = f"{message} at {location}"
    if when := server_time_label(data.get("time")):
        message = f"{message} ({when})"
    return message


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[[str, str, Callable[[Event], dict[str, str]]], None],
) -> None:
    """Describe the car bus event."""

    @callback
    def async_describe_car_event(event: Event) -> dict[str, str]:
        data = event.data
        row = {
            LOGBOOK_ENTRY_NAME: "BESTIN Car",
            LOGBOOK_ENTRY_MESSAGE: car_message(data),
            LOGBOOK_ENTRY_ICON: ICONS.get(data.get("event_type"), "mdi:car"),
        }
        if entity_id := data.get("entity_id"):
            row[LOGBOOK_ENTRY_ENTITY_ID] = entity_id
        return row

    async_describe_event(DOMAIN, EVENT_BESTIN_CAR, async_describe_car_event)
