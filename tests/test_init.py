# Copyright (c) 2026 MHI IR Climate contributors
"""Tests for setup, unloading and repairs."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers.translation import async_get_translations

from custom_components.mhi_ir_climate.const import DOMAIN

from .common import TEMPERATURE_SENSOR, setup_entry

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.issue_registry import IssueRegistry
    from pytest_homeassistant.common import MockConfigEntry


async def test_load_and_unload(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """The config entry loads and unloads."""
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.NOT_LOADED


async def test_missing_sensor_raises_a_translated_repair(
    hass: HomeAssistant, config_entry: MockConfigEntry, issue_registry: IssueRegistry
) -> None:
    """A removed sensor raises a repair with text, and clears when it returns."""
    hass.states.async_remove(TEMPERATURE_SENSOR)
    await setup_entry(hass, config_entry)

    issue_id = f"invalid_configured_entities_{config_entry.entry_id}"
    issue = issue_registry.async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    translations = await async_get_translations(hass, "en", "issues", [DOMAIN])
    prefix = f"component.{DOMAIN}.issues.{issue.translation_key}"
    assert f"{prefix}.title" in translations
    assert f"{prefix}.description" in translations

    hass.states.async_set(TEMPERATURE_SENSOR, "21")
    await hass.async_block_till_done()
    assert issue_registry.async_get_issue(DOMAIN, issue_id) is None
