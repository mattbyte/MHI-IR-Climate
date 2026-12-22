# Copyright (c) 2026 MHI IR Climate contributors
"""Tests for restoring climate settings and reading room sensors."""

from __future__ import annotations

import json
import logging
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    UnitOfTemperature,
)
from homeassistant.core import State
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import (
    async_fire_time_changed,
    mock_restore_cache_with_extra_data,
)

from custom_components.mhi_ir_climate.const import (
    CONF_HUMIDITY_SENSOR,
    CONF_TEMPERATURE_SENSOR,
)

from .common import (
    CLIMATE_ENTITY,
    HUMIDITY_SENSOR,
    TEMPERATURE_SENSOR,
    call_climate,
    climate_state,
    saved_settings,
    setup_entry,
)

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory
    from homeassistant.core import HomeAssistant
    from pytest_homeassistant.common import MockConfigEntry
    from pytest_homeassistant.components.infrared.common import (
        MockInfraredEmitterEntity,
    )

COMPLETE_SETTINGS = {
    "version": 1,
    "hvac_mode": "heat",
    "last_on_hvac_mode": "heat",
    "temperature": 21,
    "fan_mode": "High",
    "preset_mode": "eco",
    "swing_mode": "30 Deg",
    "swing_horizontal_mode": "Left",
    "last_swing_mode": "30 Deg",
    "last_swing_horizontal_mode": "Left",
    "current_temperature": 19.5,
    "current_humidity": 65,
    "boost_ends_at": None,
}


async def _restore(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    extra: dict[str, Any] | None = None,
    state: str = STATE_UNAVAILABLE,
    attributes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Set up the entry from saved data and return its resulting settings."""
    saved = State(CLIMATE_ENTITY, state, attributes)
    mock_restore_cache_with_extra_data(hass, [(saved, extra or {})])
    await setup_entry(hass, entry)
    return await saved_settings(hass)


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [
        ("74.12", UnitOfTemperature.FAHRENHEIT, 23.4),
        ("23.4", UnitOfTemperature.CELSIUS, 23.4),
        ("23.4", None, 23.4),
        ("unavailable", UnitOfTemperature.FAHRENHEIT, 19.5),
        ("unknown", UnitOfTemperature.FAHRENHEIT, 19.5),
        ("nan", UnitOfTemperature.FAHRENHEIT, 19.5),
        ("50", "%", 19.5),
    ],
)
async def test_room_sensor_units_and_fallback(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    value: str,
    unit: str | None,
    expected: float,
) -> None:
    """Readings are converted, and unusable ones keep the saved value."""
    await _restore(hass, config_entry, COMPLETE_SETTINGS)
    attributes = {ATTR_UNIT_OF_MEASUREMENT: unit} if unit else {}
    hass.states.async_set(TEMPERATURE_SENSOR, value, attributes)
    await hass.async_block_till_done()

    assert climate_state(hass).attributes["current_temperature"] == expected
    settings = await saved_settings(hass)
    assert settings["current_temperature"] == pytest.approx(expected)


async def test_unavailable_restarts_preserve_settings(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    emitter: MockInfraredEmitterEntity,
) -> None:
    """Repeated restarts without the emitter lose nothing and send nothing."""
    hass.states.async_set(emitter.entity_id, STATE_UNAVAILABLE)
    settings: dict[str, Any] = COMPLETE_SETTINGS
    for _ in range(3):
        settings = await _restore(hass, config_entry, json.loads(json.dumps(settings)))
        assert climate_state(hass).state == STATE_UNAVAILABLE
        assert settings == COMPLETE_SETTINGS
        assert await hass.config_entries.async_unload(config_entry.entry_id)

    await _restore(hass, config_entry, settings)
    hass.states.async_set(emitter.entity_id, "ready")
    await hass.async_block_till_done()
    assert climate_state(hass).state == "heat"
    assert await saved_settings(hass) == COMPLETE_SETTINGS
    assert not emitter.send_command_calls


async def test_off_restores_last_mode_for_turn_on(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    emitter: MockInfraredEmitterEntity,
) -> None:
    """Turning on after a restart uses the last active mode."""
    extra = {
        "version": 1,
        "hvac_mode": "off",
        "last_on_hvac_mode": "heat",
        "temperature": 21,
    }
    await _restore(hass, config_entry, extra)
    assert climate_state(hass).state == "off"
    assert not emitter.send_command_calls

    await call_climate(hass, "turn_on")
    state = climate_state(hass)
    assert state.state == "heat"
    assert state.attributes["temperature"] == extra["temperature"]
    assert len(emitter.send_command_calls) == 1


async def test_invalid_saved_fields_use_legacy_state(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Valid saved fields win, and invalid ones fall back one by one."""
    legacy = {"temperature": 22, "fan_mode": "High"}
    extra = {
        "version": 1,
        "hvac_mode": "heat",
        "last_on_hvac_mode": [],
        "temperature": "bad",
        "fan_mode": {},
        "preset_mode": [],
    }
    settings = await _restore(hass, config_entry, extra, "cool", legacy)
    assert settings["hvac_mode"] == "heat"
    assert settings["last_on_hvac_mode"] == "heat"
    assert settings["temperature"] == legacy["temperature"]
    assert settings["fan_mode"] == "High"


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"version": 99, "temperature": 24},
        *(
            {"version": 1, "temperature": value}
            for value in (float("nan"), float("inf"), float("-inf"), "bad", {}, True)
        ),
    ],
)
async def test_unusable_saved_data_uses_legacy_state(
    hass: HomeAssistant, config_entry: MockConfigEntry, extra: dict[str, Any]
) -> None:
    """Missing, unknown and invalid saved data falls back to the old state."""
    legacy = {"temperature": 21}
    settings = await _restore(hass, config_entry, extra, "heat", legacy)
    assert settings["temperature"] == legacy["temperature"]
    assert settings["last_on_hvac_mode"] == "heat"


@pytest.mark.parametrize(("temperature", "expected"), [(10, 18), (40, 30)])
async def test_saved_temperature_is_clamped(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    temperature: int,
    expected: int,
) -> None:
    """A saved temperature outside the supported range is clamped."""
    extra = {"version": 1, "hvac_mode": "heat", "temperature": temperature}
    settings = await _restore(hass, config_entry, extra)
    assert settings["temperature"] == expected


async def test_first_setup_does_not_warn(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A new entity starts off with defaults, without a warning."""
    await setup_entry(hass, config_entry)
    assert climate_state(hass).state == "off"
    assert "Incomplete saved climate settings" not in caplog.text


async def test_unrecoverable_state_warns(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    emitter: MockInfraredEmitterEntity,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Settings lost by an older version are reported, and nothing is sent."""
    with caplog.at_level(logging.WARNING):
        await _restore(hass, config_entry, state="unknown")
    assert climate_state(hass).state == "off"
    assert "Incomplete saved climate settings" in caplog.text
    assert not emitter.send_command_calls


@pytest.mark.parametrize(
    ("saved", "expected"),
    [
        (
            {"hvac_mode": "heat", "preset_mode": "boost"},
            {"preset_mode": "boost", "fan_mode": "Auto"},
        ),
        ({"hvac_mode": "dry", "fan_mode": "High"}, {"fan_mode": "Auto"}),
        (
            {"hvac_mode": "dry", "preset_mode": "Eco", "swing_mode": "3D Auto"},
            {"preset_mode": "eco", "fan_mode": "Auto"},
        ),
    ],
)
async def test_mode_rules_apply_after_restore(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    emitter: MockInfraredEmitterEntity,
    saved: dict[str, Any],
    expected: dict[str, Any],
) -> None:
    """Restored settings are made consistent without sending IR."""
    extra = {"version": 1, "temperature": 21, **saved}
    settings = await _restore(hass, config_entry, extra)
    assert settings["hvac_mode"] == saved["hvac_mode"]
    assert expected.items() <= settings.items()
    assert settings["swing_mode"] == "Stop"
    assert settings["swing_horizontal_mode"] == "Stop"
    assert not emitter.send_command_calls


async def test_sensor_dropout_keeps_latest_reading(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """A sensor that drops out leaves its last reading, not the saved one."""
    await _restore(hass, config_entry, COMPLETE_SETTINGS)
    latest = 26.0
    for value in (str(latest), STATE_UNAVAILABLE, "nan"):
        hass.states.async_set(TEMPERATURE_SENSOR, value)
        await hass.async_block_till_done()
        assert climate_state(hass).attributes["current_temperature"] == latest


async def test_removed_sensors_clear_saved_readings(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Readings are not restored once their sensor is no longer configured."""
    hass.config_entries.async_update_entry(
        config_entry,
        options={CONF_TEMPERATURE_SENSOR: None, CONF_HUMIDITY_SENSOR: None},
    )
    settings = await _restore(hass, config_entry, COMPLETE_SETTINGS)
    assert settings["current_temperature"] is None
    assert settings["current_humidity"] is None


@pytest.mark.parametrize("value", ["nan", "inf"])
async def test_nonfinite_humidity_is_ignored(
    hass: HomeAssistant, config_entry: MockConfigEntry, value: str
) -> None:
    """A humidity reading that is not a number does not block updates."""
    hass.states.async_set(HUMIDITY_SENSOR, value)
    await _restore(hass, config_entry, COMPLETE_SETTINGS)
    state = climate_state(hass)
    assert state.state == "heat"
    assert state.attributes["current_humidity"] == COMPLETE_SETTINGS["current_humidity"]


@pytest.mark.parametrize(
    ("saved_minutes", "minutes_left"),
    [(5, 5), (60, 15), (None, 15), ("bad", 15)],
)
async def test_boost_continues_after_restore(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    saved_minutes: int | str | None,
    minutes_left: int,
) -> None:
    """Boost keeps its end time, and never lasts more than 15 minutes."""
    ends_at = saved_minutes
    if isinstance(saved_minutes, int):
        ends_at = (dt_util.utcnow() + timedelta(minutes=saved_minutes)).isoformat()
    extra = {
        "version": 1,
        "hvac_mode": "cool",
        "temperature": 21,
        "preset_mode": "boost",
        "boost_ends_at": ends_at,
    }
    await _restore(hass, config_entry, extra)
    for minutes, expected in ((minutes_left - 1, "boost"), (2, "none")):
        freezer.tick(timedelta(minutes=minutes))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert climate_state(hass).attributes["preset_mode"] == expected


async def test_boost_that_ended_while_stopped_is_cleared(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Boost is off after a restart that outlasted it."""
    extra = {
        "version": 1,
        "hvac_mode": "cool",
        "temperature": 21,
        "preset_mode": "boost",
        "boost_ends_at": (dt_util.utcnow() - timedelta(minutes=1)).isoformat(),
    }
    settings = await _restore(hass, config_entry, extra)
    assert settings["preset_mode"] == "none"
    assert settings["boost_ends_at"] is None
