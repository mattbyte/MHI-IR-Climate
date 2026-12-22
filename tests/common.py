# Copyright (c) 2026 MHI IR Climate contributors
"""Shared helpers for the MHI IR Climate tests."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.climate import DOMAIN as CLIMATE_DOMAIN
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.helpers.restore_state import async_get as async_get_restore_data

from custom_components.mhi_ir_climate.ir_protocol import FRAME_LENGTH, ONE_SPACE_US

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, State
    from infrared_protocols.commands import Command
    from pytest_homeassistant.common import MockConfigEntry

CLIMATE_ENTITY = "climate.test_ac"
HUMIDITY_SENSOR = "sensor.room_humidity"
TEMPERATURE_SENSOR = "sensor.room_temperature"


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set up a config entry and wait for its entities."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def call_climate(hass: HomeAssistant, service: str, **data: Any) -> None:
    """Call a climate action on the test entity."""
    await hass.services.async_call(
        CLIMATE_DOMAIN,
        service,
        {ATTR_ENTITY_ID: CLIMATE_ENTITY, **data},
        blocking=True,
    )


def climate_state(hass: HomeAssistant) -> State:
    """Return the state of the test climate entity."""
    state = hass.states.get(CLIMATE_ENTITY)
    assert state is not None
    return state


async def saved_settings(hass: HomeAssistant) -> dict[str, Any]:
    """Return the settings Home Assistant would save for the climate entity."""
    restore_data = async_get_restore_data(hass)
    for stored in restore_data.async_get_stored_states():
        if stored.state.entity_id == CLIMATE_ENTITY:
            assert stored.extra_data is not None
            return stored.extra_data.as_dict()
    msg = f"{CLIMATE_ENTITY} has no saved settings"
    raise AssertionError(msg)


def decode_frame(command: Command) -> bytes:
    """Decode the frame bytes from the timings an emitter received."""
    spaces = command.get_raw_timings()[3:-1:2]
    bits = [-space == ONE_SPACE_US for space in spaces]
    assert len(bits) == FRAME_LENGTH * 8
    return bytes(
        sum(bit << position for position, bit in enumerate(bits[start : start + 8]))
        for start in range(0, len(bits), 8)
    )
