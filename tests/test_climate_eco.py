# Copyright (c) 2026 MHI IR Climate contributors
"""Tests for the Eco and Boost preset and 3D Auto rules."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import pytest
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant.common import async_fire_time_changed

from .common import call_climate, climate_state, decode_frame, setup_entry

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant.common import MockConfigEntry
    from pytest_homeassistant.components.infrared.common import (
        MockInfraredEmitterEntity,
    )


@pytest.fixture(autouse=True)
async def _loaded_entry(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    await setup_entry(hass, config_entry)


async def _pass_boost_timeout(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.tick(timedelta(minutes=16))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


@pytest.mark.parametrize("hvac_mode", ["cool", "heat", "dry", "heat_cool"])
async def test_eco_has_no_timeout(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hvac_mode: str
) -> None:
    """Eco stays active in every mode that supports it."""
    await call_climate(hass, "set_hvac_mode", hvac_mode=hvac_mode)
    await call_climate(hass, "set_preset_mode", preset_mode="eco")
    await _pass_boost_timeout(hass, freezer)
    assert climate_state(hass).attributes["preset_mode"] == "eco"


async def test_boost_clears_after_timeout_without_ir(
    hass: HomeAssistant,
    emitter: MockInfraredEmitterEntity,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Boost ends in Home Assistant when it ends on the unit."""
    await call_climate(hass, "set_hvac_mode", hvac_mode="cool")
    await call_climate(hass, "set_preset_mode", preset_mode="boost")
    emitter.send_command_calls.clear()
    await _pass_boost_timeout(hass, freezer)
    assert climate_state(hass).attributes["preset_mode"] == "none"
    assert not emitter.send_command_calls


@pytest.mark.parametrize("hvac_mode", ["off", "fan_only"])
async def test_eco_is_rejected_in_unsupported_modes(
    hass: HomeAssistant, emitter: MockInfraredEmitterEntity, hvac_mode: str
) -> None:
    """Eco raises an error and sends nothing in other modes."""
    await call_climate(hass, "set_hvac_mode", hvac_mode=hvac_mode)
    emitter.send_command_calls.clear()
    with pytest.raises(HomeAssistantError):
        await call_climate(hass, "set_preset_mode", preset_mode="eco")
    assert climate_state(hass).attributes["preset_mode"] == "none"
    assert not emitter.send_command_calls


async def test_eco_survives_supported_modes_only(hass: HomeAssistant) -> None:
    """Eco survives dry and heat, and clears in fan only and off."""
    await call_climate(hass, "set_hvac_mode", hvac_mode="cool")
    await call_climate(hass, "set_preset_mode", preset_mode="eco")
    for hvac_mode in ("dry", "heat"):
        await call_climate(hass, "set_hvac_mode", hvac_mode=hvac_mode)
        assert climate_state(hass).attributes["preset_mode"] == "eco"

    for hvac_mode in ("fan_only", "off"):
        await call_climate(hass, "set_hvac_mode", hvac_mode="cool")
        await call_climate(hass, "set_preset_mode", preset_mode="eco")
        await call_climate(hass, "set_hvac_mode", hvac_mode=hvac_mode)
        assert climate_state(hass).attributes["preset_mode"] == "none"


async def test_eco_preserves_selected_fan_mode(
    hass: HomeAssistant, emitter: MockInfraredEmitterEntity
) -> None:
    """Eco overrides the fan on the unit, not in Home Assistant."""
    await call_climate(hass, "set_hvac_mode", hvac_mode="cool")
    await call_climate(hass, "set_fan_mode", fan_mode="High")
    await call_climate(hass, "set_preset_mode", preset_mode="eco")
    assert climate_state(hass).attributes["fan_mode"] == "High"

    await call_climate(hass, "set_fan_mode", fan_mode="Low")
    attributes = climate_state(hass).attributes
    assert attributes["fan_mode"] == "Low"
    assert attributes["preset_mode"] == "eco"
    assert "f906" in decode_frame(emitter.send_command_calls[-1]).hex()


@pytest.mark.parametrize("preset_mode", ["eco", "boost"])
async def test_preset_exits_3d_auto_to_last_swing(
    hass: HomeAssistant, preset_mode: str
) -> None:
    """Eco and Boost return both axes to their last fixed position."""
    await call_climate(hass, "set_hvac_mode", hvac_mode="cool")
    await call_climate(hass, "set_swing_mode", swing_mode="30 Deg")
    await call_climate(hass, "set_swing_horizontal_mode", swing_horizontal_mode="Left")
    await call_climate(hass, "set_swing_mode", swing_mode="3D Auto")
    assert climate_state(hass).attributes["swing_horizontal_mode"] == "3D Auto"

    await call_climate(hass, "set_preset_mode", preset_mode=preset_mode)
    attributes = climate_state(hass).attributes
    assert attributes["swing_mode"] == "30 Deg"
    assert attributes["swing_horizontal_mode"] == "Left"


@pytest.mark.parametrize("preset_mode", ["eco", "boost"])
async def test_preset_falls_back_to_stop_and_rejects_3d_auto(
    hass: HomeAssistant, emitter: MockInfraredEmitterEntity, preset_mode: str
) -> None:
    """3D Auto ends when a preset starts, and is refused while it is active."""
    await call_climate(hass, "set_hvac_mode", hvac_mode="cool")
    await call_climate(hass, "set_preset_mode", preset_mode=preset_mode)
    emitter.send_command_calls.clear()

    with pytest.raises(HomeAssistantError):
        await call_climate(hass, "set_swing_mode", swing_mode="3D Auto")
    with pytest.raises(HomeAssistantError):
        await call_climate(
            hass, "set_swing_horizontal_mode", swing_horizontal_mode="3D Auto"
        )

    attributes = climate_state(hass).attributes
    assert attributes["swing_mode"] == "Stop"
    assert attributes["swing_horizontal_mode"] == "Stop"
    assert not emitter.send_command_calls
