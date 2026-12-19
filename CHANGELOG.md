# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0-beta.4] - 2026-12-19

### Added
- Wired optional GHCR OCI certificate fetcher (`cert_fetcher.py`) behind `ENABLE_GHCR_CERT_FETCH = False` (disabled by default while release-zip bundling remains active).
- Immediate entity availability refresh when cloud broker connections connect or disconnect.
- Clear online/offline transition logging and startup connection timeout warnings.

### Fixed
- Catch network/timeout/OS errors in setup and config/reauth flows (`ConfigEntryNotReady` / `cannot_connect`) with secret redaction and clean coordinator shutdown on partial setup failure.
- Fixed startup off-by-one missed-poll counter increment before the first device reply.
- Prevented optimistic updates and raised `HomeAssistantError` when a control command cannot be published to a disconnected cloud broker.
- Wrapped malformed `brokers.json`, invalid encryption keys, and invalid PEM files in `BrokerConfigError` with temporary directory cleanup.
- Fixed diagnostics key collision when multiple devices share the same device type.
- Guarded against non-object JSON responses from Hame Cloud API and non-numeric values in `HameRelayNumber`.

## [0.1.0-beta.3] - 2026-12-18

### Fixed
- Removed built-in `cryptography` from `manifest.json` requirements to pass Hassfest validation.
- Added bundled brand icons (`custom_components/hame_relay/brand/icon.png` and `icon@2x.png`) to pass all 10/10 HACS marketplace validation checks.

## [0.1.0-beta.2] - 2026-12-18

### Added
- Automated HACS `zip_release` build workflow (`.github/workflows/release.yml`) that bundles cloud connection certificates into `hame_relay.zip` at release time from GitHub Actions Secrets — enabling zero-config HACS installation without committing keys to Git.

## [0.1.0-beta.1] - 2026-12-18

### Added
- Initial pre-release of **Hame Relay (Direct Cloud)** — a single native Home Assistant custom component that replaces the `hame-relay` + `hm2mqtt` + local MQTT broker stack.
- **Zero local MQTT broker required**: connects directly to the Hame/Marstek cloud endpoints (`hame-2024` and `hame-2025`) using mTLS internally.
- **Hame Cloud HTTP API client** (`eu.hamedata.com`) with automatic device discovery, retry/backoff handling, secret redaction, and cloud session diagnostics.
- **Full device routing matrix & topic encryption engine** ported from `tomquist/hame-relay`:
  - All 28 device profiles (`HMA`, `HMB`, `HMF`, `HMK`, `HMJ`, `HMG`, `VNSE3`, `VNSA`, `VNSD`, `VNSEMINI`, `HMM`, `HMN`, `JPLS`, `HME-2/3/4/5`, `TPM-CN`, `TPM2-0`, `SMR-0/1/2`, `HMI`, `HMD`, `HMH`, `SDH`, etc.).
  - Exact salt-based (`cq`) topic ID derivation (`StreamUtil`, `CodeUtil`, `HexUtil`, `CommonHelper`) verified against upstream test vectors.
  - AES-128-CBC topic ID encryption for 2025 cloud brokers and AstraMeter synthetic MAC handling.
  - Cloud broker subscription batching (8 topics per packet, 50 subscriptions per connection).
- **Native Home Assistant entities** (`sensor`, `binary_sensor`, `switch`, `number`, `select`, `button`) ported from `tomquist/hm2mqtt` for:
  - Marstek B2500 V1 (`HMB`) and V2/V3 (`HMA`, `HMF`, `HMJ`, `HMK`)
  - Marstek Venus C / E / E 3.0 / A / D (`HMG`, `VNSE3`, `VNSA`, `VNSD`)
  - Marstek Venus E Mini (`VNSEMINI`, beta)
  - Marstek Jupiter C / E / Plus (`HMM`, `HMN`, `JPLS`)
  - Marstek CT002 Smart Meter (`HME-2`, `HME-4`, `TPM-CN`, `TPM2`)
  - Marstek CT003 Smart Meter Reader (`HME-3`, `HME-5`, `SMR`)
  - Marstek HMI Micro Inverter (`HMI`) with lifetime energy rollover correction
- **Monotonic counter protection** to prevent corrupt backward drops on `total_increasing` energy sensors.
- **UI Config Flow, Re-authentication Flow, Options Flow, and Diagnostics** (with automatic secret redaction).
- **HACS marketplace compatibility** (`hacs.json`, `manifest.json`, GitHub Actions CI with `pytest`, HACS validation, and Hassfest).
