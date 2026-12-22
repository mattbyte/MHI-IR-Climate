# Copyright (c) 2026 MHI IR Climate contributors
"""Tests for the config and options flows."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_NAME
from homeassistant.data_entry_flow import FlowResultType

from custom_components.mhi_ir_climate.const import (
    CONF_BASE_FRAME_HEX,
    CONF_EMITTER_ENTITY_ID,
    CONF_HUMIDITY_SENSOR,
    CONF_TEMPERATURE_SENSOR,
    DOMAIN,
)
from custom_components.mhi_ir_climate.ir_protocol import DEFAULT_BASE_FRAME_HEX

from .common import setup_entry

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant.common import MockConfigEntry
    from pytest_homeassistant.components.infrared.common import (
        MockInfraredEmitterEntity,
    )


def _user_input(emitter: MockInfraredEmitterEntity, **changes: Any) -> dict[str, Any]:
    return {
        CONF_NAME: "Living AC",
        CONF_EMITTER_ENTITY_ID: emitter.entity_id,
        CONF_BASE_FRAME_HEX: DEFAULT_BASE_FRAME_HEX,
        **changes,
    }


async def test_user_flow_creates_entry(
    hass: HomeAssistant, emitter: MockInfraredEmitterEntity
) -> None:
    """The user flow creates an entry, once per name and emitter."""
    for expected in (FlowResultType.CREATE_ENTRY, FlowResultType.ABORT):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], _user_input(emitter)
        )
        assert result["type"] is expected
    assert result["reason"] == "already_configured"


async def test_user_flow_without_emitters_aborts(hass: HomeAssistant) -> None:
    """Setup needs an infrared emitter."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_emitters"


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        (CONF_BASE_FRAME_HEX, "00", "invalid_base_frame"),
        (CONF_EMITTER_ENTITY_ID, "infrared.missing", "invalid_emitter"),
        (CONF_HUMIDITY_SENSOR, "sensor.missing", "invalid_sensor"),
    ],
)
async def test_user_flow_recovers_from_errors(
    hass: HomeAssistant,
    emitter: MockInfraredEmitterEntity,
    field: str,
    value: str,
    error: str,
) -> None:
    """Invalid input shows an error, and corrected input is accepted."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _user_input(emitter, **{field: value})
    )
    assert result["errors"] == {field: error}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _user_input(emitter)
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_options_flow_clears_optional_sensor(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    emitter: MockInfraredEmitterEntity,
) -> None:
    """Leaving a sensor empty in the options removes it."""
    await setup_entry(hass, config_entry)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _user_input(emitter)
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options[CONF_TEMPERATURE_SENSOR] is None


async def test_options_flow_renames_entry_with_one_reload(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    emitter: MockInfraredEmitterEntity,
) -> None:
    """A new name is used for the entry title too."""
    await setup_entry(hass, config_entry)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    with patch.object(
        hass.config_entries, "async_reload", wraps=hass.config_entries.async_reload
    ) as reload_entry:
        await hass.config_entries.options.async_configure(
            result["flow_id"], _user_input(emitter)
        )
        await hass.async_block_till_done()
    assert config_entry.title == "Living AC"
    assert config_entry.options[CONF_NAME] == "Living AC"
    reload_entry.assert_called_once()
