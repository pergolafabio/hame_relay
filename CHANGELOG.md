# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0-beta.3] - 2026-12-19

### Fixed
- **Full command audit across all 8 device families** against upstream `tomquist/hm2mqtt`:
  - **Venus (`HMG`/`VNSE3`/`VNSA`/`VNSD`):** Fixed `working_mode` (`automatic`=`cd=2,md=0`, `manual`=`cd=2,md=1`, `trading`=`cd=2,md=2`, `ai`=`cd=2,md=5,nl=1`), `backup_enabled` (`bc=`), `surplus_feed_in` (`full_d=`), `local_api_enabled` (`api=`), `depth_of_discharge` (`88%`→`dod=0`), and safe `factory_reset` (`cd=5,rs=2`).
  - **B2500 V1 & V2/V3:** Fixed non-flash command code mapping (`noFlashCommands`), `discharge_depth` (`cd=19,md=` instead of `cd=11`), `charging_mode` (`cd=17`), `adaptive_mode` (`cd=18`), `battery_output_threshold` (`cd=6`), `surplus_feed_in` (`cd=31,touchuan_disa=0|1`), `factory_reset` (`cd=11`), cell data poll (`cd=13`), and `sync_time` (`wy=0`).
  - **Venus E Mini:** Added `ups` working mode (`0..3`), fixed `discharge_depth` (`do=`), inverted `led_enabled` (`led=0|1`), and fixed `bluetooth_advertising` (`cd=55,adv=2|1`).
  - **Jupiter:** Fixed AI mode (`nl=1`), `surplus_feed_in` (`full_d=`), `factory_reset` (`cd=5,rs=2`), and separate `cel_s` battery status map (`0=keep, 1=charging, 2=discharging`).
  - **HMI Micro Inverter:** Fixed `max_output_power` (`cd=8,p1=`) and `grid_connection_ban` (`cd=22,p1=`).
- **Venus telemetry & entity alignment** to match `tomquist/hm2mqtt` verbatim:
  - Fixed `cel_p` (now **Battery Capacity** = `cel_p * 10` Wh instead of Battery Power W), `cel_s` (**Battery Working Status**: `1=notWorking, 2=charging, 3=discharging`), `led`, `fu` (surplus feed-in), `api`, `peak_status`, and unscaled `b_tem`.
  - Added **Working Status** (`grd_t`), **Off Grid Power** (`grd_f`), **CT Status** (`gct_s`), **Battery Power** (`bp`), **Grid Power** (`gp`), **BMS State of Charge**, and **BMS Version**, and matched all Venus entity names/IDs to `hm2mqtt`.

## [0.1.0-beta.2] - 2026-12-19

### Fixed
- Always default Hame/Marstek cloud mTLS connections to port `8883` even when broker URLs use the `mqtt://` scheme without an explicit port (fixes devices staying unavailable after setup).
- Wired `paho-mqtt` `on_log` callback so MQTT/TLS errors are surfaced in Home Assistant logs instead of failing silently.
- Suppressed noisy pre-fetch "Broker not configured" warnings during initial first-time setup before automatic GHCR credential provisioning runs.

## [0.1.0-beta.1] - 2026-12-19

### Added
- Initial pre-release of **Hame Relay (Direct Cloud)** — a single native Home Assistant custom component that replaces the `hame-relay` + `hm2mqtt` + local MQTT broker stack.
- **Zero local MQTT broker required**: connects directly to the Hame/Marstek cloud endpoints (`hame-2024` and `hame-2025`) using mTLS internally, with automatic credential provisioning on first setup.
- **Hame Cloud HTTP API client** (`eu.hamedata.com`) with automatic device discovery, retry/backoff handling, secret redaction, and cloud session diagnostics.
- **Full device routing matrix & topic encryption engine** ported from `tomquist/hame-relay`:
  - All 28 device profiles (`HMA`, `HMB`, `HMF`, `HMK`, `HMJ`, `HMG`, `VNSE3`, `VNSA`, `VNSD`, `VNSEMINI`, `HMM`, `HMN`, `JPLS`, `HME-2/3/4/5`, `TPM-CN`, `TPM2-0`, `SMR-0/1/2`, `HMI`, `HMD`, `HMH`, `SDH`, etc.).
  - Exact salt-based (`cq`) topic ID derivation (`StreamUtil`, `CodeUtil`, `HexUtil`, `CommonHelper`) verified against upstream test vectors.
  - AES-128-CBC topic ID encryption for 2025 cloud brokers and AstraMeter synthetic MAC handling.
  - Cloud broker subscription batching (8 topics per packet, 50 subscriptions per connection) and immediate availability updates on broker connect/disconnect.
- **Native Home Assistant entities** (`sensor`, `binary_sensor`, `switch`, `number`, `select`, `button`) matching `tomquist/hm2mqtt` device & entity naming for:
  - Marstek B2500 V1 (`HMB`) and V2/V3 (`HMA`, `HMF`, `HMJ`, `HMK`)
  - Marstek Venus C / E / E 3.0 / A / D (`HMG`, `VNSE3`, `VNSA`, `VNSD`)
  - Marstek Venus E Mini (`VNSEMINI`, beta)
  - Marstek Jupiter C / E / Plus (`HMM`, `HMN`, `JPLS`)
  - Marstek CT002 Smart Meter (`HME-2`, `HME-4`, `TPM-CN`, `TPM2`)
  - Marstek CT003 Smart Meter Reader (`HME-3`, `HME-5`, `SMR`)
  - Marstek HMI Micro Inverter (`HMI`) with lifetime energy rollover correction
- **Monotonic counter protection** to prevent corrupt backward drops on `total_increasing` energy sensors.
- **UI Config Flow, Re-authentication Flow, Options Flow, and Diagnostics** (with automatic secret redaction and multi-device support).
- **HACS & Hassfest compatibility** (`hacs.json`, `manifest.json`, bundled brand icons, and GitHub Actions CI).
