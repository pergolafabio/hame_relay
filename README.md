# Hame Relay (Direct Cloud) for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg?style=for-the-badge)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/v/release/pergolafabio/hame_relay?include_prereleases&style=for-the-badge)](https://github.com/pergolafabio/hame_relay/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/pergolafabio/hame_relay/ci.yml?branch=main&style=for-the-badge)](https://github.com/pergolafabio/hame_relay/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge)](LICENSE)

A **single, native Home Assistant custom component** for **Marstek / Hame** energy storage systems, smart meters, and micro inverters — **without requiring a local MQTT broker, the Home Assistant MQTT integration, or any add-ons**.

It combines the cloud discovery, routing matrix, and topic encryption of [tomquist/hame-relay](https://github.com/tomquist/hame-relay) with the telemetry parsers, transforms, and controls of [tomquist/hm2mqtt](https://github.com/tomquist/hm2mqtt) directly inside Home Assistant.

---

## Architecture

Instead of running Mosquitto + HA MQTT Integration + `hame-relay` Add-on + `hm2mqtt` Add-on, everything runs natively in one custom component:

```mermaid
flowchart LR
    Device[Marstek / Hame Device] <-->|Cloud Telemetry & Commands| Cloud[Hame / Marstek Cloud]
    Cloud <-->|Direct mTLS Connection| HA["Home Assistant<br/>custom_components/hame_relay"]
    HA -->|Native Entities| UI["Sensors, Switches, Numbers,<br/>Selects, Buttons"]
```

---

## Supported Devices

| Family | Device Types | Highlights |
|---|---|---|
| **Marstek B2500 V1** | `HMB-*` | Battery SoC/Capacity, PV1/PV2 power & status, Out1/Out2 power & switches, Charging Mode, Output Threshold, DoD, Cell voltages |
| **Marstek B2500 V2 / V3** | `HMA-*`, `HMF-*`, `HMJ-*`, `HMK-*` | Battery SoC/Capacity, PV1/PV2, Out1/Out2, Smart Meter power, Charging Mode, Adaptive Mode, Surplus Feed-in, DoD, Sync Time, Cell voltages |
| **Marstek Venus C / E / E 3.0 / A / D** | `HMG-*`, `VNSE3-*`, `VNSA-*`, `VNSD-*` | Battery SoC/Power/Status, AC Power, Daily/Monthly/Total energy, PV1–PV4, Working Mode, Recharge Mode, DoD, Max Charge/Discharge Power, Backup (EPS), LED, Surplus Feed-in, Local API, BLE Advertising, BMS/Cell data, Network Info |
| **Marstek Venus E Mini** *(beta)* | `VNSEMINI-*` | Grid/Load Power, Battery SoC/Energy, Working Mode, DoD, LED, BLE Advertising, Network Info |
| **Marstek Jupiter C / E / Plus** | `HMM-*`, `HMN-*`, `JPLS-*` | PV1–PV4 Power & Active, Daily/Monthly/Yearly Solar Energy, Grid Output, Battery SoC/Power/Status, Working Mode, DoD, Surplus Feed-in, BLE Advertising, BMS/Cell data |
| **Marstek CT002 Smart Meter** | `HME-2`, `HME-4`, `TPM-CN`, `TPM2-*` | Per-phase & Total Power, Phase Measurement Reversed switches, Slave Count, HME-4 (fw ≥ 124) Voltage/Current & Positive/Negative Energy |
| **Marstek CT003 Smart Meter Reader** | `HME-3`, `HME-5`, `SMR-*` | Per-phase & Total Power, Total Energy, P1 Device Connected, Slave Count |
| **Marstek HMI Micro Inverter** | `HMI-*` | Daily/Weekly/Monthly/Total Energy (with rollover fix), PV1–PV4 V/I/P, Grid V/Hz/Power, Chip Temp, Max Output Power, Grid Connection Ban |

---

## Installation

### Option 1: HACS (Recommended)

1. Open **HACS** in Home Assistant.
2. Click the three dots (`⋮`) in the top-right corner and select **Custom repositories**.
3. Add `https://github.com/pergolafabio/hame_relay` with category **Integration**.
4. Search for **Hame Relay (Direct Cloud)** and click **Download**.
5. Restart Home Assistant.

### Option 2: Manual Installation

1. Download the latest release from [GitHub Releases](https://github.com/pergolafabio/hame_relay/releases).
2. Copy `custom_components/hame_relay` into your Home Assistant `<config>/custom_components/` directory.
3. Restart Home Assistant.

---

## Cloud Certificates

- **HACS / GitHub Release installs (Recommended):** Ready to use out of the box — `hame_relay.zip` bundles the required cloud connection files automatically at release time (injected from GitHub Actions Secrets, never committed to Git).
- **Manual / source installs:** Place your certificate files in `<ha_config>/hame_relay/certs/` (persists across updates) or specify a custom folder in the integration's **Options**:

```text
<ha_config>/hame_relay/certs/
├── ca.crt
├── hame-2024-url
├── hame-2024.crt
├── hame-2024.key
├── hame-2025-url
├── hame-2025.crt
├── hame-2025.key
└── hame-2025-topic-encryption-key
```

*(You only need the files for the broker generation(s) your devices use: `hame-2024` and/or `hame-2025`.)*

---

## Configuration

1. In Home Assistant, go to **Settings → Devices & Services → Add Integration**.
2. Search for **Hame Relay (Direct Cloud)**.
3. Enter your **Hame / Marstek Account Email** and **Password**.
   > **Tip:** Just like with `hame-relay`, it is recommended to share your devices with a secondary Marstek account and use that account here so your primary mobile app session is not logged out.
4. Choose your preferred **Polling Interval** (default: `60s`) and whether to enable **Cell / BMS Data** polling.
5. Click **Submit** — all devices in your account are automatically discovered and created with native entities!

### Options

Click **Configure** on the integration card at any time to adjust:
- **Polling interval** (`10`–`3600` seconds)
- **Consecutive missed polls before marking offline** (default: `3`)
- **Poll individual battery cell / BMS data** (`true`/`false`)
- **Custom certificates directory** (optional override)

---

## Credits & Upstream Projects

This project would not be possible without the extensive protocol research and open-source tools created by **[@tomquist](https://github.com/tomquist)** and contributors:

- **[tomquist/hame-relay](https://github.com/tomquist/hame-relay)** — Hame Cloud API, device routing matrix, and salt/AES topic encryption.
- **[tomquist/hm2mqtt](https://github.com/tomquist/hm2mqtt)** — Device payload definitions, transforms, monotonic guards, and control commands.

Want to help improve device support for the whole Marstek community? See [CONTRIBUTING.md](CONTRIBUTING.md) for how to contribute to both this integration and the upstream projects!

---

## Interoperability Notice

This software is developed solely for achieving interoperability between legally owned Marstek/Hame hardware and Home Assistant, in accordance with EU Directive 2009/24/EC Article 6. No proprietary certificates or credentials are distributed in this repository.
