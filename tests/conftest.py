# Copyright (c) 2026 MHI IR Climate contributors
"""Fixtures for the MHI IR Climate tests."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from homeassistant.const import CONF_NAME
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.infrared.common import (
    MockInfraredEmitterEntity,
    init_infrared_fixture_helper,
    mock_infrared_emitter_entity_fixture_helper,
)

from custom_components.mhi_ir_climate.const import (
    CONF_BASE_FRAME_HEX,
    CONF_EMITTER_ENTITY_ID,
    CONF_HUMIDITY_SENSOR,
    CONF_TEMPERATURE_SENSOR,
    DOMAIN,
)
from custom_components.mhi_ir_climate.ir_protocol import DEFAULT_BASE_FRAME_HEX

from .common import HUMIDITY_SENSOR, TEMPERATURE_SENSOR

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


@pytest.fixture
async def emitter(hass: HomeAssistant) -> MockInfraredEmitterEntity:
    """Add a mock infrared emitter to Home Assistant."""
    await init_infrared_fixture_helper(hass)
    return await mock_infrared_emitter_entity_fixture_helper(hass)


@pytest.fixture
def config_entry(
    hass: HomeAssistant, emitter: MockInfraredEmitterEntity
) -> MockConfigEntry:
    """Add a config entry that has not been set up yet."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Test AC",
        unique_id="test_ac",
        data={
            CONF_NAME: "Test AC",
            CONF_EMITTER_ENTITY_ID: emitter.entity_id,
            CONF_BASE_FRAME_HEX: DEFAULT_BASE_FRAME_HEX,
            CONF_HUMIDITY_SENSOR: HUMIDITY_SENSOR,
            CONF_TEMPERATURE_SENSOR: TEMPERATURE_SENSOR,
        },
    )
    entry.add_to_hass(hass)
    hass.states.async_set(HUMIDITY_SENSOR, "unknown")
    hass.states.async_set(TEMPERATURE_SENSOR, "unknown")
    return entry
