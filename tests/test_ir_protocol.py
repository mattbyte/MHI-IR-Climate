# Copyright (c) 2026 MHI IR Climate contributors
"""Tests for the MHI frame encoding."""

from __future__ import annotations

import pytest

from custom_components.mhi_ir_climate.ir_protocol import (
    DEFAULT_BASE_FRAME_HEX,
    FAN_BYTE,
    FAN_COMP_BYTE,
    FAN_MODES,
    PRESET_BYTE,
    PRESET_COMP_BYTE,
    SWING_LR_BYTE,
    ACFrameSettings,
    build_ac_frame_bytes,
    build_mhi_ir_command,
    normalize_preset_mode,
    validate_base_frame_hex,
)

from .common import decode_frame


def _settings(fan_mode: str = "Auto", preset_mode: str = "eco") -> ACFrameSettings:
    return ACFrameSettings(
        mode="cool",
        temperature_c=24,
        power_on=True,
        base_frame_hex=DEFAULT_BASE_FRAME_HEX,
        fan_mode=fan_mode,
        preset_mode=preset_mode,
        swing_ud="Stop",
        swing_lr="Stop",
    )


def test_eco_matches_captured_frame() -> None:
    """Eco encoding matches the supplied decoder capture."""
    frame = build_ac_frame_bytes(_settings())
    assert frame.hex().upper() == "52AEC31AE5F609F807F9063FC037C8FF007F80"


def test_off_matches_handset_capture() -> None:
    """
    An off frame matches the RLA502A700L capture from issue 3.

    The horizontal swing pair is not compared, because the capture's 0xDC is not
    one of the mapped swing codes.
    """
    capture = bytes.fromhex("52AEC31AE5FB04F906FF00DF20DC23FF007B84")
    frame = build_ac_frame_bytes(
        ACFrameSettings(
            mode="heat",
            temperature_c=23,
            power_on=False,
            base_frame_hex=DEFAULT_BASE_FRAME_HEX,
            auto_clean=True,
            swing_ud="0 Deg",
            swing_lr="Straight",
        )
    )
    swing_lr_end = SWING_LR_BYTE + 2
    assert frame[:SWING_LR_BYTE] == capture[:SWING_LR_BYTE]
    assert frame[swing_lr_end:] == capture[swing_lr_end:]


@pytest.mark.parametrize("fan_mode", FAN_MODES)
def test_eco_overrides_every_selected_fan_speed(fan_mode: str) -> None:
    """Eco uses its own fan code and the normal preset code."""
    frame = build_ac_frame_bytes(_settings(fan_mode))
    assert frame[FAN_BYTE : FAN_COMP_BYTE + 1].hex() == "f906"
    assert frame[PRESET_BYTE : PRESET_COMP_BYTE + 1].hex() == "ff00"


@pytest.mark.parametrize("preset_mode", ["Eco", "ECO"])
def test_eco_normalization_is_case_insensitive(preset_mode: str) -> None:
    """Preset names are accepted in any case."""
    assert normalize_preset_mode(preset_mode) == "eco"


@pytest.mark.parametrize(
    ("preset_mode", "first_byte", "expected"),
    [
        ("boost", FAN_BYTE, "f708"),
        ("Silent", PRESET_BYTE, "7f80"),
        ("Night Setback", PRESET_BYTE, "bf40"),
    ],
)
def test_other_preset_encodings(
    preset_mode: str, first_byte: int, expected: str
) -> None:
    """Each preset writes its code and complement."""
    frame = build_ac_frame_bytes(_settings(preset_mode=preset_mode))
    assert frame[first_byte : first_byte + 2].hex() == expected


def test_command_timings_carry_the_frame() -> None:
    """The timings handed to the emitter decode back to the frame."""
    settings = _settings()
    command = build_mhi_ir_command(settings)
    assert decode_frame(command) == build_ac_frame_bytes(settings)


@pytest.mark.parametrize("base_frame_hex", ["not hex", "00" * 18, "00" * 20])
def test_invalid_base_frame_is_rejected(base_frame_hex: str) -> None:
    """A base frame has to be 19 bytes of hexadecimal."""
    with pytest.raises(ValueError, match=r"hexadecimal|19 bytes"):
        validate_base_frame_hex(base_frame_hex)
