# MHI IR Climate

![MHI IR Climate logo](custom_components/mhi_ir_climate/brand/logo.png)

<!-- ha-marketplace:exclude-start -->
[![Validate](https://github.com/mattbyte/MHI-IR-Climate/actions/workflows/validate.yml/badge.svg)](https://github.com/mattbyte/MHI-IR-Climate/actions/workflows/validate.yml)
[![Test](https://github.com/mattbyte/MHI-IR-Climate/actions/workflows/test.yml/badge.svg)](https://github.com/mattbyte/MHI-IR-Climate/actions/workflows/test.yml)
<!-- ha-marketplace:exclude-end -->

MHI IR Climate is a Home Assistant custom integration for controlling Mitsubishi Heavy Industries ZSA-series air conditioners, commonly known as the Avanti series, through Home Assistant's native `infrared` platform.

It creates a normal Home Assistant `climate` entity for an IR-only air conditioner and sends complete Mitsubishi Heavy Industries IR state frames through a selected infrared emitter. It is designed to work with native infrared emitters, including Zigbee IR blasters exposed through Zigbee2MQTT's native infrared support.

## ✅ What You Need

- Home Assistant 2026.11.0 or newer.
- A native Home Assistant `infrared` emitter entity in the room with the air conditioner.
- For supported Tuya/Zosung-style Zigbee IR blasters, use Zigbee2MQTT's native infrared support. This is the recommended method for exposing Zigbee IR blasters as native Home Assistant `infrared` emitter entities.
- A supported Mitsubishi Heavy Industries ZSA/Avanti indoor unit or a compatible model using the same 19-byte command frame.

## 🧪 Tested Hardware

This integration was built from decoded IR captures for:

- Mitsubishi Heavy Industries DXK09ZSA-W with remote RLA502A720.
- Mitsubishi Heavy Industries SRK35ZSA-W with remote RLA502A700L.
- Tuya/Zosung-style Zigbee IR blasters exposed to Home Assistant as native infrared emitters.
- Broadlink RM4 Mini IR blaster through the official Home Assistant Broadlink integration.

Community reports in [issue #3](https://github.com/mattbyte/MHI-IR-Climate/issues/3) also confirm:

- Broadlink RM4 Pro through the official Home Assistant Broadlink integration, used with an SRK35ZSA-W and RLA502A700L remote, including clean-cycle turn-off.
- An Australian Bronte 7.1 kW unit with the RLA502A700L remote and an RM4 Pro, using the unchanged default base frame. Cooling, vertical and horizontal louvre control, and clean-cycle turn-off from cooling were confirmed. The exact indoor-unit model remains unconfirmed; the reporter identified the SRK71ZRA-W / DXK24ZRA-W model range.

These reports cover the functions listed above. A shared remote model is a useful compatibility clue, but does not establish support for every unit or feature.

<!-- ha-marketplace:exclude-start -->
## 🚀 Installation

Install through the Home Assistant Marketplace, which is built into Home Assistant and replaces the separate HACS integration.

1. Open this repository in your Marketplace, then download **MHI IR Climate**:

   [![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=mattbyte&repository=MHI-IR-Climate&category=integration)

   Home Assistant offers to add it as a custom repository if it is not in the Marketplace catalog.
2. Restart Home Assistant.

To install without the Marketplace, copy `custom_components/mhi_ir_climate` into the `custom_components` folder of your Home Assistant configuration, then restart.
<!-- ha-marketplace:exclude-end -->

## ⚙️ Configuration

Add one integration entry per air conditioner, from **Settings** > **Devices & services** > **Add integration** or with this button:

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=mhi_ir_climate)

During setup, choose:

- **Name**: The climate entity name, such as `Living AC`.
- **Infrared emitter**: The native `infrared` emitter entity in the same room.
- **Base IR frame**: A 19-byte hexadecimal base frame. Most users should leave the default:

```text
52aec31ae5f609f807ff004db25aa5ff007f80
```

- **Room temperature sensor**: Optional sensor shown as the climate current temperature. If the sensor becomes unavailable, its last reading stays on display.
- **Room humidity sensor**: Optional sensor shown as the climate current humidity.

The device model shown in Home Assistant is fixed as **MHI ZSA Series (Avanti)** because the current protocol profile is shared by the tested ZSA/Avanti units.

If a configured infrared emitter, temperature sensor, or humidity sensor is removed or renamed, Home Assistant raises a repair issue for the affected MHI IR Climate entry. Open the integration's **Configure** options to select a valid replacement or clear an optional sensor.

## 🕹️ Features

- Adds a Home Assistant `climate` entity from the UI.
- Links each climate entity to a selected native `infrared` emitter entity.
- Supports `off`, `cool`, `heat`, `dry`, `fan only`, and `heat/cool` HVAC modes.
- Supports target temperatures from 18 C to 30 C in 1 C steps.
- Supports fan speeds: `Auto`, `Very Low`, `Low`, `Medium`, and `High`.
- Supports `Boost`, `Eco`, `Silent`, and `Night Setback` climate presets. Eco is available in every active mode except fan only, while `Night Setback` switches the entity to heat mode before sending the IR command.
- Clears `Boost` in Home Assistant state after 15 minutes without sending another IR command, including when Home Assistant restarts in the meantime.
- Keeps `Eco` active without a timeout and uses the unit's Eco fan override while preserving the selected fan speed in Home Assistant.
- Supports vertical swing modes: `3D Auto`, `Stop`, `0 Deg`, `30 Deg`, `45 Deg`, `60 Deg`, `90 Deg`, and `Moving`.
- Supports horizontal swing modes: `3D Auto`, `Stop`, `Hard Left`, `Left`, `Straight`, `Right`, `Hard Right`, `Wide`, `Narrow`, and `Moving`.
- Keeps `3D Auto` coupled across both swing axes, while restoring the other axis to its last non-3D mode when a normal swing mode is selected.
- Exits `3D Auto` when `Boost` or `Eco` is enabled and rejects `3D Auto` requests while either preset remains active.
- Falls back to the last non-3D swing modes, or `Stop` when unknown, when `dry` or `fan only` mode is active because `3D Auto` is not available in those modes.
- Restores the last HVAC mode, target temperature, fan mode, preset, and swing mode after Home Assistant restarts.

Climate settings are saved separately from entity availability. If the infrared emitter is unavailable during a restart or integration reload, the climate entity stays unavailable but retains its remembered settings until the emitter returns. Restoration and emitter recovery do not automatically transmit IR.

If the emitter reports an error, the command is not kept: Home Assistant shows an error and the entity stays as it was, so you can try again.

Existing saved states are supported on upgrade. Settings already lost by an older version cannot be reconstructed: reselect the intended mode and temperature once. Incomplete saved settings produce a warning in the Home Assistant log. Persistence uses Home Assistant's normal restore-storage lifecycle; abrupt power loss may still lose changes made since its last save.

## 🧰 Device Controls

The integration also adds configuration entities on the device page:

- **Power LED brightness** select: `Dim`, `Normal`, and `Off`.
- **Installation position** select: `Left`, `Centre`, and `Right`. This command can only be sent while the air conditioner is off.
- **Auto clean** switch, including clean-cycle turn-off commands for cool, dry, and heat/cool modes.
- **Force send IR command** button for resending the current Home Assistant state when the physical unit and Home Assistant are out of sync.

Installation position defaults to **Centre**, the unit's factory default, and restores the last selection made in Home Assistant. The displayed value is assumed: the integration cannot read the unit's stored position or detect changes made with the physical remote. Like the factory remote, it sends a position-setting command only when you explicitly change the selection while the unit is off. Ordinary commands using the default base frame leave the stored position unchanged.

Selecting the already-displayed position sends no command, and **Force send IR command** does not resend the installation position. If the physical remote has changed it, select a different position and then the desired position while the unit is off to synchronize it.

## 📡 How It Works

IR-controlled air conditioners usually expect every command to describe the whole desired state, not just the changed setting. When you change mode, temperature, fan, swing, preset, or a supported device setting, this integration builds a complete MHI frame and sends it as raw infrared timings through Home Assistant's `infrared.async_send_command` helper.

For supported Zosung/Tuya Zigbee IR blasters, Zigbee2MQTT's native infrared support handles IR transport through the selected Home Assistant `infrared` emitter entity.

## ⚠️ Current Limitations

- Only captured ZSA/Avanti command mappings are implemented.
- IR is one-way. The climate entity is optimistic and restores its last known state, but it cannot confirm what the physical air conditioner actually did.

## 🛠️ Development Notes

The protocol builder in `custom_components/mhi_ir_climate/ir_protocol.py` is based on decoded IR captures and the original working pyscript encoder. It keeps the MHI frame manipulation local to this integration and leaves IR transport and Zigbee payload encoding to Home Assistant's native infrared emitter layer.

Installation position uses mask `0x60` in byte 17. The default base frame contains `0x60`, meaning **leave the stored position unchanged**, rather than an unconfigured or fourth position. Explicit position commands encode `Left = 0x00`, `Right = 0x20`, or `Centre = 0x40`. Normal commands preserve these bits from the configured base frame; changing them in a custom base frame changes that behavior.

See [CONTRIBUTING.md](CONTRIBUTING.md) for the development setup, tests, and release process.
