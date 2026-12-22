# Copyright (c) 2026 MHI IR Climate contributors
"""Climate platform for MHI IR Climate."""

from __future__ import annotations

import contextlib
import logging
from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING, Any, cast

from homeassistant.components import infrared
from homeassistant.components.climate import ClimateEntity, ClimateEntityFeature
from homeassistant.components.climate.const import (
    ATTR_CURRENT_HUMIDITY,
    ATTR_CURRENT_TEMPERATURE,
    ATTR_FAN_MODE,
    ATTR_HVAC_MODE,
    ATTR_PRESET_MODE,
    ATTR_SWING_HORIZONTAL_MODE,
    ATTR_SWING_MODE,
    PRESET_BOOST,
    PRESET_NONE,
    HVACMode,
)
from homeassistant.const import (
    ATTR_TEMPERATURE,
    ATTR_UNIT_OF_MEASUREMENT,
    CONF_NAME,
    PRECISION_TENTHS,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    ATTR_INFRARED_EMITTER_ENTITY_ID,
    ATTR_LAST_ON_HVAC_MODE,
    ATTR_LAST_SWING_HORIZONTAL_MODE,
    ATTR_LAST_SWING_MODE,
    ATTR_MODEL,
    CONF_BASE_FRAME_HEX,
    CONF_EMITTER_ENTITY_ID,
    CONF_HUMIDITY_SENSOR,
    CONF_TEMPERATURE_SENSOR,
    DEVICE_MODEL,
    DOMAIN,
)
from .ir_protocol import (
    DEFAULT_AUTO_CLEAN,
    DEFAULT_FAN_MODE,
    DEFAULT_LED_BRIGHTNESS,
    FAN_MODES,
    PRESET_ECO,
    PRESET_MODES,
    PRESET_NIGHT_SETBACK,
    SWING_HORIZONTAL_MODES,
    SWING_MODES,
    ACFrameSettings,
    build_mhi_ir_command,
    normalize_preset_mode,
)

if TYPE_CHECKING:
    from datetime import datetime

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

DEFAULT_TARGET_TEMPERATURE = 24
MIN_TARGET_TEMPERATURE = 18
MAX_TARGET_TEMPERATURE = 30
SUPPORTED_HVAC_MODES = (
    HVACMode.OFF,
    HVACMode.COOL,
    HVACMode.HEAT,
    HVACMode.DRY,
    HVACMode.FAN_ONLY,
    HVACMode.HEAT_COOL,
)
ON_HVAC_MODES = tuple(mode for mode in SUPPORTED_HVAC_MODES if mode != HVACMode.OFF)
PRESET_HVAC_MODES = (HVACMode.COOL, HVACMode.HEAT, HVACMode.HEAT_COOL)
ECO_PRESET_HVAC_MODES = (*PRESET_HVAC_MODES, HVACMode.DRY)
AUTO_CLEAN_HVAC_MODES = (HVACMode.COOL, HVACMode.DRY, HVACMode.HEAT_COOL)
MODES_WITHOUT_3D_AUTO = (HVACMode.DRY, HVACMode.FAN_ONLY)
PRESETS_WITHOUT_3D_AUTO = (PRESET_BOOST, PRESET_ECO)
BOOST_PRESET_SECONDS = 15 * 60
SWING_3D_AUTO = "3D Auto"
SWING_STOP = "Stop"
_LOGGER = logging.getLogger(__name__)


@dataclass
class MHIClimateExtraStoredData(ExtraStoredData):
    """Climate settings saved independently of entity availability."""

    settings: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        """Return the settings with their storage version."""
        return {"version": 1, **self.settings}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the climate entity for a config entry."""
    runtime_data = hass.data[DOMAIN][entry.entry_id]
    entity = MHIIRClimateEntity(hass, entry, runtime_data)
    runtime_data["climate_entity"] = entity
    async_add_entities([entity])


class MHIIRClimateEntity(ClimateEntity, RestoreEntity):
    """Optimistic MHI climate entity backed by an infrared emitter."""

    _attr_has_entity_name = False
    _attr_max_temp = MAX_TARGET_TEMPERATURE
    _attr_min_temp = MIN_TARGET_TEMPERATURE
    _attr_precision = PRECISION_TENTHS
    _attr_should_poll = False
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.SWING_MODE
        | ClimateEntityFeature.SWING_HORIZONTAL_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_target_temperature_step = 1
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        data: dict[str, Any],
    ) -> None:
        """Initialize the climate entity."""
        self.hass = hass
        self._entry = entry
        self._runtime_data = data
        config = data["config"]
        self._emitter_entity_id = config[CONF_EMITTER_ENTITY_ID]
        self._temperature_sensor_entity_id = _optional_entity_id(
            config.get(CONF_TEMPERATURE_SENSOR)
        )
        self._humidity_sensor_entity_id = _optional_entity_id(
            config.get(CONF_HUMIDITY_SENSOR)
        )
        self._base_frame_hex = config[CONF_BASE_FRAME_HEX]
        self._name = config[CONF_NAME]
        self._last_on_hvac_mode = HVACMode.COOL
        self._last_swing_mode: str | None = None
        self._last_swing_horizontal_mode: str | None = None
        self._cancel_boost_reset = None

        self._attr_name = self._name
        self._attr_unique_id = entry.unique_id or entry.entry_id
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "manufacturer": "Mitsubishi Heavy Industries",
            "model": DEVICE_MODEL,
            "name": self._name,
        }
        self._attr_hvac_modes = list(SUPPORTED_HVAC_MODES)
        self._attr_hvac_mode = HVACMode.OFF
        self._attr_fan_modes = list(FAN_MODES)
        self._attr_fan_mode = DEFAULT_FAN_MODE
        self._attr_preset_modes = list(PRESET_MODES)
        self._attr_preset_mode = PRESET_NONE
        self._attr_swing_modes = list(SWING_MODES)
        self._attr_swing_mode = SWING_3D_AUTO
        self._attr_swing_horizontal_modes = list(SWING_HORIZONTAL_MODES)
        self._attr_swing_horizontal_mode = SWING_3D_AUTO
        self._attr_native_target_temperature = DEFAULT_TARGET_TEMPERATURE
        self._attr_native_current_temperature = None
        self._attr_current_humidity = None

    async def async_added_to_hass(self) -> None:
        """Restore state and subscribe to sensor/emitter changes."""
        await super().async_added_to_hass()
        await self._async_restore_previous_state()
        self.async_on_remove(self._cancel_boost_preset_reset)

        tracked_entity_ids = [self._emitter_entity_id]
        if self._temperature_sensor_entity_id:
            tracked_entity_ids.append(self._temperature_sensor_entity_id)
        if self._humidity_sensor_entity_id:
            tracked_entity_ids.append(self._humidity_sensor_entity_id)

        self.async_on_remove(
            async_track_state_change_event(
                self.hass,
                tracked_entity_ids,
                self._async_tracked_state_changed,
            )
        )

    @property
    def available(self) -> bool:
        """Return whether the configured infrared emitter is available."""
        state = self.hass.states.get(self._emitter_entity_id)
        return state is not None and state.state != STATE_UNAVAILABLE

    @property
    def native_current_temperature(self) -> float | None:
        """Return the current room temperature."""
        return self._read_sensor_float(
            self._temperature_sensor_entity_id,
            cast("float | None", self._attr_native_current_temperature),
            temperature_unit=self._attr_native_temperature_unit,
        )

    @property
    def current_humidity(self) -> int | None:
        """Return the current room humidity."""
        humidity = self._read_sensor_float(
            self._humidity_sensor_entity_id,
            cast("float | None", self._attr_current_humidity),
        )
        return None if humidity is None else round(humidity)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return integration-specific state attributes."""
        return {
            ATTR_INFRARED_EMITTER_ENTITY_ID: self._emitter_entity_id,
            ATTR_LAST_ON_HVAC_MODE: self._last_on_hvac_mode.value,
            ATTR_LAST_SWING_MODE: self._last_swing_mode,
            ATTR_LAST_SWING_HORIZONTAL_MODE: self._last_swing_horizontal_mode,
            ATTR_MODEL: DEVICE_MODEL,
        }

    async def async_set_hvac_mode(self, hvac_mode: HVACMode | str) -> None:
        """Set HVAC mode and send a matching IR command."""
        mode = _coerce_hvac_mode(hvac_mode)
        if mode not in SUPPORTED_HVAC_MODES:
            msg = f"Unsupported HVAC mode: {hvac_mode}"
            raise HomeAssistantError(msg)

        previous_mode = _coerce_hvac_mode(cast("HVACMode | str", self._attr_hvac_mode))
        powering_off = mode == HVACMode.OFF and previous_mode in ON_HVAC_MODES
        start_auto_clean = (
            powering_off
            and previous_mode in AUTO_CLEAN_HVAC_MODES
            and self._auto_clean_for_command()
        )

        self._attr_hvac_mode = mode
        if mode in ON_HVAC_MODES:
            self._last_on_hvac_mode = mode
        if not _preset_available_for_hvac_mode(
            cast("str", self._attr_preset_mode), mode
        ):
            self._set_preset_mode_without_ir(PRESET_NONE)
        self._ensure_fan_available_for_mode(mode)
        self._ensure_swing_available_for_mode(mode)

        self.async_write_ha_state()
        await self._async_send_current_state(
            off_hvac_mode=previous_mode if powering_off else None,
            start_auto_clean=start_auto_clean,
        )

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set target temperature and send an IR command if the unit is on."""
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is not None:
            self._attr_native_target_temperature = _clamp_temperature(temperature)

        if hvac_mode := kwargs.get(ATTR_HVAC_MODE):
            await self.async_set_hvac_mode(hvac_mode)
            return

        self.async_write_ha_state()
        if self._attr_hvac_mode != HVACMode.OFF:
            await self._async_send_current_state()

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set preset mode."""
        try:
            preset_mode = normalize_preset_mode(preset_mode)
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err

        if preset_mode not in self._attr_preset_modes:
            msg = f"Unsupported preset mode: {preset_mode}"
            raise HomeAssistantError(msg)

        if preset_mode not in (PRESET_NONE, PRESET_NIGHT_SETBACK) and not (
            _preset_available_for_hvac_mode(
                preset_mode,
                _coerce_hvac_mode(cast("HVACMode | str", self._attr_hvac_mode)),
            )
        ):
            available_modes = (
                "cool, heat, dry, or heat/cool"
                if preset_mode == PRESET_ECO
                else "cool, heat, or heat/cool"
            )
            msg = f"Preset mode {preset_mode} is only available in {available_modes}"
            raise HomeAssistantError(msg)

        if preset_mode == PRESET_NIGHT_SETBACK:
            self._attr_hvac_mode = HVACMode.HEAT
            self._last_on_hvac_mode = HVACMode.HEAT

        if preset_mode in PRESETS_WITHOUT_3D_AUTO:
            self._exit_3d_auto()

        self._set_preset_mode_without_ir(preset_mode)
        self.async_write_ha_state()
        if self._attr_hvac_mode != HVACMode.OFF:
            await self._async_send_current_state()

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set fan speed and send an IR command if the unit is on."""
        if fan_mode not in self._attr_fan_modes:
            msg = f"Unsupported fan mode: {fan_mode}"
            raise HomeAssistantError(msg)

        self._attr_fan_mode = (
            DEFAULT_FAN_MODE if self._attr_hvac_mode == HVACMode.DRY else fan_mode
        )
        self.async_write_ha_state()
        if self._attr_hvac_mode != HVACMode.OFF:
            await self._async_send_current_state()

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        """Set vertical swing mode and send an IR command if the unit is on."""
        if swing_mode not in self._attr_swing_modes:
            msg = f"Unsupported swing mode: {swing_mode}"
            raise HomeAssistantError(msg)
        if (
            swing_mode == SWING_3D_AUTO
            and self._attr_preset_mode in PRESETS_WITHOUT_3D_AUTO
        ):
            msg = (
                f"3D Auto is not available while preset mode "
                f"{self._attr_preset_mode} is active"
            )
            raise HomeAssistantError(msg)

        self._set_vertical_swing_mode(swing_mode)
        self.async_write_ha_state()
        if self._attr_hvac_mode != HVACMode.OFF:
            await self._async_send_current_state()

    async def async_set_swing_horizontal_mode(
        self,
        swing_horizontal_mode: str,
    ) -> None:
        """Set horizontal swing mode and send an IR command if the unit is on."""
        if swing_horizontal_mode not in self._attr_swing_horizontal_modes:
            msg = f"Unsupported horizontal swing mode: {swing_horizontal_mode}"
            raise HomeAssistantError(msg)
        if (
            swing_horizontal_mode == SWING_3D_AUTO
            and self._attr_preset_mode in PRESETS_WITHOUT_3D_AUTO
        ):
            msg = (
                f"3D Auto is not available while preset mode "
                f"{self._attr_preset_mode} is active"
            )
            raise HomeAssistantError(msg)

        self._set_horizontal_swing_mode(swing_horizontal_mode)
        self.async_write_ha_state()
        if self._attr_hvac_mode != HVACMode.OFF:
            await self._async_send_current_state()

    async def async_turn_on(self) -> None:
        """Turn on using the last active mode."""
        await self.async_set_hvac_mode(self._last_on_hvac_mode)

    @property
    def extra_restore_state_data(self) -> MHIClimateExtraStoredData:
        """Keep settings even when HA omits unavailable entity attributes."""
        return MHIClimateExtraStoredData(
            {
                ATTR_HVAC_MODE: self._attr_hvac_mode,
                ATTR_LAST_ON_HVAC_MODE: self._last_on_hvac_mode,
                ATTR_TEMPERATURE: self._attr_native_target_temperature,
                ATTR_FAN_MODE: self._attr_fan_mode,
                ATTR_PRESET_MODE: self._attr_preset_mode,
                ATTR_SWING_MODE: self._attr_swing_mode,
                ATTR_SWING_HORIZONTAL_MODE: self._attr_swing_horizontal_mode,
                ATTR_LAST_SWING_MODE: self._last_swing_mode,
                ATTR_LAST_SWING_HORIZONTAL_MODE: self._last_swing_horizontal_mode,
                ATTR_CURRENT_TEMPERATURE: self.native_current_temperature,
                ATTR_CURRENT_HUMIDITY: self.current_humidity,
            }
        )

    async def async_turn_off(self) -> None:
        """Turn the AC off."""
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def _async_restore_previous_state(self) -> None:
        """Restore settings from HA restore storage, with legacy fallback."""
        previous_state = await self.async_get_last_state()
        extra = await self.async_get_last_extra_data()
        if previous_state is None and extra is None:
            return

        attributes = _validated_restore_settings(
            {**previous_state.attributes, ATTR_HVAC_MODE: previous_state.state}
            if previous_state is not None
            else {}
        )
        if extra is not None:
            stored = extra.as_dict()
            if isinstance(stored, dict) and stored.get("version") == 1:
                attributes.update(_validated_restore_settings(stored))
        if ATTR_HVAC_MODE not in attributes or ATTR_TEMPERATURE not in attributes:
            _LOGGER.warning(
                "Incomplete saved climate settings for %s; unavailable values "
                "will use defaults. Reselect the intended mode and temperature",
                self._name,
            )

        self._restore_hvac_modes(attributes)

        if (temperature := attributes.get(ATTR_TEMPERATURE)) is not None:
            self._attr_native_target_temperature = temperature
        if (fan_mode := attributes.get(ATTR_FAN_MODE)) is not None:
            self._attr_fan_mode = fan_mode
        if (preset_mode := attributes.get(ATTR_PRESET_MODE)) is not None:
            self._attr_preset_mode = preset_mode

        self._restore_swing_modes(attributes)
        self._apply_mode_rules_after_restore()

        self._attr_native_current_temperature = attributes.get(ATTR_CURRENT_TEMPERATURE)
        self._attr_current_humidity = attributes.get(ATTR_CURRENT_HUMIDITY)

    def _restore_hvac_modes(self, attributes: dict[str, Any]) -> None:
        """Restore the current and last active HVAC modes."""
        hvac_mode = HVACMode(attributes.get(ATTR_HVAC_MODE, HVACMode.OFF))
        self._attr_hvac_mode = hvac_mode
        if hvac_mode in ON_HVAC_MODES:
            self._last_on_hvac_mode = hvac_mode
        if (last_on_hvac_mode := attributes.get(ATTR_LAST_ON_HVAC_MODE)) is not None:
            self._last_on_hvac_mode = HVACMode(last_on_hvac_mode)

    def _restore_swing_modes(self, attributes: dict[str, Any]) -> None:
        """Restore the current and last non-3D swing modes."""
        swing_mode = attributes.get(ATTR_SWING_MODE)
        if swing_mode is not None:
            self._attr_swing_mode = swing_mode
            if swing_mode != SWING_3D_AUTO:
                self._last_swing_mode = swing_mode

        horizontal_mode = attributes.get(ATTR_SWING_HORIZONTAL_MODE)
        if horizontal_mode is not None:
            self._attr_swing_horizontal_mode = horizontal_mode
            if horizontal_mode != SWING_3D_AUTO:
                self._last_swing_horizontal_mode = horizontal_mode

        self._last_swing_mode = attributes.get(
            ATTR_LAST_SWING_MODE, self._last_swing_mode
        )
        self._last_swing_horizontal_mode = attributes.get(
            ATTR_LAST_SWING_HORIZONTAL_MODE, self._last_swing_horizontal_mode
        )
        self._reconcile_restored_swing_modes(
            horizontal_was_stored=horizontal_mode is not None
        )

    def _apply_mode_rules_after_restore(self) -> None:
        """Make restored settings consistent with the restored HVAC mode."""
        if (
            self._attr_preset_mode == PRESET_NIGHT_SETBACK
            and self._attr_hvac_mode in PRESET_HVAC_MODES
        ):
            self._attr_hvac_mode = HVACMode.HEAT
            self._last_on_hvac_mode = HVACMode.HEAT
        elif not _preset_available_for_hvac_mode(
            cast("str", self._attr_preset_mode), self._attr_hvac_mode
        ):
            self._set_preset_mode_without_ir(PRESET_NONE)
        elif self._attr_preset_mode == PRESET_BOOST:
            self._schedule_boost_preset_reset()
        if self._attr_preset_mode in PRESETS_WITHOUT_3D_AUTO:
            self._exit_3d_auto()
        self._ensure_fan_available_for_mode(self._attr_hvac_mode)
        self._ensure_swing_available_for_mode(self._attr_hvac_mode)

    @callback
    def _async_tracked_state_changed(
        self, _event: Event[EventStateChangedData]
    ) -> None:
        """Update HA state when a configured source entity changes."""
        self.async_write_ha_state()

    async def _async_send_current_state(
        self,
        *,
        off_hvac_mode: HVACMode | None = None,
        start_auto_clean: bool = False,
        install_position: str | None = None,
    ) -> None:
        """Send an IR command representing the entity's current target state."""
        power_on = self._attr_hvac_mode != HVACMode.OFF
        command_hvac_mode = (
            self._attr_hvac_mode
            if power_on
            else off_hvac_mode or self._last_on_hvac_mode
        )
        mode = _hvac_mode_to_protocol_mode(command_hvac_mode)
        temperature = _clamp_temperature(
            self._attr_native_target_temperature or DEFAULT_TARGET_TEMPERATURE
        )

        try:
            settings = ACFrameSettings(
                mode=mode,
                temperature_c=temperature,
                power_on=power_on,
                base_frame_hex=self._base_frame_hex,
                auto_clean=self._auto_clean_for_command(),
                fan_mode=self._fan_mode_for_command(),
                led_brightness=self._led_brightness_for_command(),
                preset_mode=cast("str", self._attr_preset_mode),
                start_auto_clean=start_auto_clean,
                install_position=install_position,
                swing_ud=cast("str | None", self._attr_swing_mode),
                swing_lr=cast("str | None", self._attr_swing_horizontal_mode),
            )
            command = build_mhi_ir_command(settings)
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err

        await infrared.async_send_command(
            self.hass,
            self._emitter_entity_id,
            command,
            context=self._context,
        )

    def _read_sensor_float(
        self,
        entity_id: str | None,
        fallback: float | None,
        *,
        temperature_unit: str | None = None,
    ) -> float | None:
        """Read a numeric sensor state."""
        state = self.hass.states.get(entity_id) if entity_id is not None else None
        if state is None:
            return fallback

        if temperature_unit is None:
            return _state_float(state, fallback)

        # Restored temperatures are already native. Convert only live readings.
        value = _state_float(state, None)
        if value is None or not isfinite(value):
            return fallback
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        if unit is None or unit == temperature_unit:
            return value
        if unit not in TemperatureConverter.VALID_UNITS:
            return fallback
        return TemperatureConverter.convert(value, unit, temperature_unit)

    def _set_vertical_swing_mode(self, swing_mode: str) -> None:
        """Update vertical swing and keep 3D Auto axes coupled."""
        if swing_mode == SWING_3D_AUTO:
            if self._attr_hvac_mode in MODES_WITHOUT_3D_AUTO:
                self._ensure_swing_available_for_mode(self._attr_hvac_mode)
                return
            self._attr_swing_mode = SWING_3D_AUTO
            self._attr_swing_horizontal_mode = SWING_3D_AUTO
            return

        self._attr_swing_mode = swing_mode
        self._last_swing_mode = swing_mode

        if self._attr_swing_horizontal_mode == SWING_3D_AUTO:
            self._attr_swing_horizontal_mode = (
                self._last_swing_horizontal_mode or SWING_STOP
            )

        if self._attr_swing_horizontal_mode != SWING_3D_AUTO:
            self._last_swing_horizontal_mode = self._attr_swing_horizontal_mode

    def _set_horizontal_swing_mode(self, swing_horizontal_mode: str) -> None:
        """Update horizontal swing and keep 3D Auto axes coupled."""
        if swing_horizontal_mode == SWING_3D_AUTO:
            if self._attr_hvac_mode in MODES_WITHOUT_3D_AUTO:
                self._ensure_swing_available_for_mode(self._attr_hvac_mode)
                return
            self._attr_swing_mode = SWING_3D_AUTO
            self._attr_swing_horizontal_mode = SWING_3D_AUTO
            return

        self._attr_swing_horizontal_mode = swing_horizontal_mode
        self._last_swing_horizontal_mode = swing_horizontal_mode

        if self._attr_swing_mode == SWING_3D_AUTO:
            self._attr_swing_mode = self._last_swing_mode or SWING_STOP

        if self._attr_swing_mode != SWING_3D_AUTO:
            self._last_swing_mode = self._attr_swing_mode

    def _reconcile_restored_swing_modes(self, *, horizontal_was_stored: bool) -> None:
        """Normalize restored swing state after upgrades or partial attributes."""
        if not horizontal_was_stored and self._attr_swing_mode != SWING_3D_AUTO:
            self._attr_swing_horizontal_mode = (
                self._last_swing_horizontal_mode or SWING_STOP
            )

        if SWING_3D_AUTO in (self._attr_swing_mode, self._attr_swing_horizontal_mode):
            self._attr_swing_mode = SWING_3D_AUTO
            self._attr_swing_horizontal_mode = SWING_3D_AUTO
            return

        self._last_swing_mode = self._attr_swing_mode
        self._last_swing_horizontal_mode = self._attr_swing_horizontal_mode

    def _ensure_swing_available_for_mode(self, hvac_mode: HVACMode) -> None:
        """Dry and fan-only modes cannot send 3D Auto swing."""
        if hvac_mode not in MODES_WITHOUT_3D_AUTO:
            return

        self._exit_3d_auto()

    def _exit_3d_auto(self) -> None:
        """Restore non-3D swing positions, falling back to Stop."""
        if self._attr_swing_mode == SWING_3D_AUTO:
            self._attr_swing_mode = self._last_swing_mode or SWING_STOP
        if self._attr_swing_horizontal_mode == SWING_3D_AUTO:
            self._attr_swing_horizontal_mode = (
                self._last_swing_horizontal_mode or SWING_STOP
            )

        if self._attr_swing_mode != SWING_3D_AUTO:
            self._last_swing_mode = self._attr_swing_mode
        if self._attr_swing_horizontal_mode != SWING_3D_AUTO:
            self._last_swing_horizontal_mode = self._attr_swing_horizontal_mode

    def _ensure_fan_available_for_mode(self, hvac_mode: HVACMode) -> None:
        """Dry mode always uses auto fan."""
        if hvac_mode == HVACMode.DRY:
            self._attr_fan_mode = DEFAULT_FAN_MODE

    def _set_preset_mode_without_ir(self, preset_mode: str) -> None:
        """Update preset mode without sending an IR command."""
        self._attr_preset_mode = preset_mode
        if preset_mode == PRESET_BOOST:
            self._schedule_boost_preset_reset()
        else:
            self._cancel_boost_preset_reset()

    def _schedule_boost_preset_reset(self) -> None:
        """Schedule Boost preset to clear in Home Assistant state only."""
        self._cancel_boost_preset_reset()
        self._cancel_boost_reset = async_call_later(
            self.hass,
            BOOST_PRESET_SECONDS,
            self._boost_preset_reset_elapsed,
        )

    @callback
    def _boost_preset_reset_elapsed(self, _now: datetime) -> None:
        """Clear Boost preset without sending IR."""
        self._cancel_boost_reset = None
        if self._attr_preset_mode == PRESET_BOOST:
            self._attr_preset_mode = PRESET_NONE
            self.async_write_ha_state()

    def _cancel_boost_preset_reset(self) -> None:
        """Cancel any pending Boost reset callback."""
        if self._cancel_boost_reset is not None:
            self._cancel_boost_reset()
            self._cancel_boost_reset = None

    def _fan_mode_for_command(self) -> str:
        """Return the fan mode that can be sent for the current HVAC mode."""
        if self._attr_hvac_mode == HVACMode.DRY:
            return DEFAULT_FAN_MODE

        return cast("str", self._attr_fan_mode)

    def _led_brightness_for_command(self) -> str:
        """Return the selected LED brightness."""
        return cast(
            "str",
            self._runtime_data.get("led_brightness", DEFAULT_LED_BRIGHTNESS),
        )

    def _auto_clean_for_command(self) -> bool:
        """Return whether auto clean is enabled."""
        return bool(self._runtime_data.get("auto_clean", DEFAULT_AUTO_CLEAN))

    async def async_auto_clean_setting_changed(self, *, enabled: bool) -> None:
        """Send the state needed after the auto clean switch changes."""
        if self._attr_hvac_mode != HVACMode.OFF or not enabled:
            await self._async_send_current_state()

    async def async_send_install_position(self, install_position: str) -> None:
        """Send a one-shot installation position command."""
        if self._attr_hvac_mode != HVACMode.OFF:
            msg = "Installation position can only be changed while the AC is off"
            raise HomeAssistantError(msg)

        await self._async_send_current_state(install_position=install_position)

    async def async_send_current_state_if_on(self) -> None:
        """Send the current IR state when the climate entity is on."""
        if self._attr_hvac_mode != HVACMode.OFF:
            await self._async_send_current_state()

    async def async_force_send_current_state(self) -> None:
        """Force-send the current IR state."""
        await self._async_send_current_state()


def _validated_restore_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Validate each field separately so partial snapshots remain usable."""
    choices = {
        ATTR_HVAC_MODE: SUPPORTED_HVAC_MODES,
        ATTR_LAST_ON_HVAC_MODE: ON_HVAC_MODES,
        ATTR_FAN_MODE: FAN_MODES,
        ATTR_SWING_MODE: SWING_MODES,
        ATTR_SWING_HORIZONTAL_MODE: SWING_HORIZONTAL_MODES,
        ATTR_LAST_SWING_MODE: tuple(
            mode for mode in SWING_MODES if mode != SWING_3D_AUTO
        ),
        ATTR_LAST_SWING_HORIZONTAL_MODE: tuple(
            mode for mode in SWING_HORIZONTAL_MODES if mode != SWING_3D_AUTO
        ),
    }
    result = {
        key: settings[key]
        for key, allowed in choices.items()
        if isinstance(settings.get(key), str) and settings[key] in allowed
    }
    preset = settings.get(ATTR_PRESET_MODE)
    if isinstance(preset, str):
        with contextlib.suppress(ValueError):
            result[ATTR_PRESET_MODE] = normalize_preset_mode(preset)
    for key in (ATTR_TEMPERATURE, ATTR_CURRENT_TEMPERATURE, ATTR_CURRENT_HUMIDITY):
        value = settings.get(key)
        if isinstance(value, bool):
            continue
        try:
            number = float(value)
        except TypeError, ValueError, OverflowError:
            continue
        if isfinite(number):
            result[key] = (
                _clamp_temperature(number) if key == ATTR_TEMPERATURE else number
            )
    return result


def _optional_entity_id(value: Any) -> str | None:
    """Normalize optional entity IDs from config data."""
    if value in (None, ""):
        return None
    return str(value)


def _coerce_hvac_mode(value: HVACMode | str) -> HVACMode:
    """Coerce a service value to HVACMode."""
    try:
        return HVACMode(value)
    except ValueError as err:
        msg = f"Unsupported HVAC mode: {value}"
        raise HomeAssistantError(msg) from err


def _hvac_mode_to_protocol_mode(hvac_mode: HVACMode) -> str:
    """Map Home Assistant HVAC modes to MHI protocol modes."""
    if hvac_mode == HVACMode.HEAT:
        return "heat"
    if hvac_mode == HVACMode.DRY:
        return "dry"
    if hvac_mode == HVACMode.FAN_ONLY:
        return "fan_only"
    if hvac_mode == HVACMode.HEAT_COOL:
        return "heat_cool"
    return "cool"


def _preset_available_for_hvac_mode(
    preset_mode: str,
    hvac_mode: HVACMode,
) -> bool:
    """Return whether a preset may remain active in an HVAC mode."""
    if preset_mode == PRESET_NONE:
        return True
    if preset_mode == PRESET_ECO:
        return hvac_mode in ECO_PRESET_HVAC_MODES
    if preset_mode == PRESET_NIGHT_SETBACK:
        return hvac_mode == HVACMode.HEAT
    return hvac_mode in PRESET_HVAC_MODES


def _clamp_temperature(value: Any) -> int:
    """Clamp and round a target temperature to the supported MHI range."""
    temperature = round(float(value))
    return min(MAX_TARGET_TEMPERATURE, max(MIN_TARGET_TEMPERATURE, temperature))


def _state_float(state: State, fallback: float | None) -> float | None:
    """Convert a state object to float when available."""
    if state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
        return fallback

    return _maybe_float(state.state, fallback)


def _maybe_float(value: Any, fallback: float | None = None) -> float | None:
    """Convert a value to float or return a fallback."""
    try:
        return float(value)
    except TypeError, ValueError:
        return fallback
