# Copyright (c) 2026 MHI IR Climate contributors
"""Tests for commands that the infrared emitter does not accept."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.mhi_ir_climate.ir_protocol import MODE_BYTE

from .common import (
    call_climate,
    climate_state,
    decode_frame,
    saved_settings,
    setup_entry,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from infrared_protocols.commands import Command
    from pytest_homeassistant.common import MockConfigEntry
    from pytest_homeassistant.components.infrared.common import (
        MockInfraredEmitterEntity,
    )

AUTO_CLEAN = "switch.test_ac_auto_clean"
POWER_LED = "select.test_ac_power_led_brightness"
CLEAN_CYCLE_OFF_FROM_COOL = 0x96


@pytest.fixture(autouse=True)
async def _cooling(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    await setup_entry(hass, config_entry)
    await call_climate(hass, "set_hvac_mode", hvac_mode="cool")


def _failing(emitter: MockInfraredEmitterEntity) -> Any:
    return patch.object(
        emitter, "async_send_command", side_effect=HomeAssistantError("offline")
    )


@pytest.mark.parametrize(
    ("service", "data"),
    [
        ("turn_off", {}),
        ("set_hvac_mode", {"hvac_mode": "dry"}),
        ("set_temperature", {"temperature": 19}),
        ("set_temperature", {"temperature": 19, "hvac_mode": "heat"}),
        ("set_fan_mode", {"fan_mode": "High"}),
        ("set_preset_mode", {"preset_mode": "boost"}),
        ("set_preset_mode", {"preset_mode": "Night Setback"}),
        ("set_swing_mode", {"swing_mode": "30 Deg"}),
        ("set_swing_horizontal_mode", {"swing_horizontal_mode": "Left"}),
    ],
)
async def test_failed_command_changes_nothing(
    hass: HomeAssistant,
    emitter: MockInfraredEmitterEntity,
    service: str,
    data: dict[str, Any],
) -> None:
    """Shown and saved state stay as they were when sending fails."""
    before = climate_state(hass)
    settings = await saved_settings(hass)
    with _failing(emitter), pytest.raises(HomeAssistantError, match="offline"):
        await call_climate(hass, service, **data)

    after = climate_state(hass)
    assert (after.state, after.attributes) == (before.state, before.attributes)
    assert await saved_settings(hass) == settings


async def test_retried_off_still_starts_clean_cycle(
    hass: HomeAssistant, emitter: MockInfraredEmitterEntity
) -> None:
    """Turning off again after a failure sends the clean-cycle off."""
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": AUTO_CLEAN}, blocking=True
    )
    with _failing(emitter), pytest.raises(HomeAssistantError):
        await call_climate(hass, "turn_off")
    await call_climate(hass, "turn_off")
    frame = decode_frame(emitter.send_command_calls[-1])
    assert frame[MODE_BYTE] == CLEAN_CYCLE_OFF_FROM_COOL
    assert climate_state(hass).state == "off"


async def test_failed_command_keeps_boost_end_time(
    hass: HomeAssistant, emitter: MockInfraredEmitterEntity
) -> None:
    """A failed preset change leaves Boost and its end time in place."""
    await call_climate(hass, "set_preset_mode", preset_mode="boost")
    settings = await saved_settings(hass)
    assert settings["boost_ends_at"] is not None
    with _failing(emitter), pytest.raises(HomeAssistantError):
        await call_climate(hass, "set_preset_mode", preset_mode="none")
    assert await saved_settings(hass) == settings


@pytest.mark.parametrize(
    ("entity_id", "service", "data"),
    [
        (AUTO_CLEAN, "turn_on", {}),
        (POWER_LED, "select_option", {"option": "Off"}),
    ],
)
async def test_failed_setting_is_not_kept(
    hass: HomeAssistant,
    emitter: MockInfraredEmitterEntity,
    entity_id: str,
    service: str,
    data: dict[str, str],
) -> None:
    """A failed switch or select change is not shown or sent later."""
    await call_climate(hass, "set_temperature", temperature=22)
    expected = decode_frame(emitter.send_command_calls[-1])
    before = hass.states.get(entity_id)
    assert before is not None
    with _failing(emitter), pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            entity_id.split(".", maxsplit=1)[0],
            service,
            {"entity_id": entity_id, **data},
            blocking=True,
        )
    after = hass.states.get(entity_id)
    assert after is not None
    assert after.state == before.state
    await call_climate(hass, "set_temperature", temperature=22)
    assert decode_frame(emitter.send_command_calls[-1]) == expected


async def test_failure_does_not_undo_a_later_command(
    hass: HomeAssistant, emitter: MockInfraredEmitterEntity
) -> None:
    """Commands run in turn, so a slow failure only undoes itself."""
    temperature = 19
    started = asyncio.Event()
    release = asyncio.Event()

    async def fail_first(_command: Command) -> None:
        if not started.is_set():
            started.set()
            await release.wait()
            msg = "offline"
            raise HomeAssistantError(msg)

    with patch.object(emitter, "async_send_command", side_effect=fail_first):
        first = hass.async_create_task(
            call_climate(hass, "set_fan_mode", fan_mode="High")
        )
        await started.wait()
        second = hass.async_create_task(
            call_climate(hass, "set_temperature", temperature=temperature)
        )
        await asyncio.sleep(0)
        release.set()
        with pytest.raises(HomeAssistantError):
            await first
        await second

    settings = await saved_settings(hass)
    assert settings["fan_mode"] == "Auto"
    assert settings["temperature"] == temperature
