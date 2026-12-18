# Contributing

Thank you for your interest in contributing to **Hame Relay (Direct Cloud)**!

## Contributing to This Repository

### Local Development Setup

Prerequisites:
- Python 3.12+
- `pytest`, `paho-mqtt`, `aiohttp`, `cryptography`

```bash
git clone https://github.com/pergolafabio/hame_relay.git
cd hame_relay
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install pytest paho-mqtt aiohttp cryptography ruff
```

### Running Tests & Linting

```bash
pytest -v
ruff check custom_components tests
```

### Pull Request Guidelines

1. Fork the repository and create a feature branch (`git checkout -b feat/my-feature`).
2. Keep protocol changes aligned with upstream `tomquist/hame-relay` and `tomquist/hm2mqtt` whenever possible.
3. Add or update unit tests in `tests/` for new device profiles, transforms, or parsers.
4. Ensure `pytest` and `ruff` pass cleanly before opening a PR.
5. **Never commit** private certificates, keys, tokens, or real account credentials.

---

## Contributing Upstream to the Marstek Open-Source Ecosystem

This integration is built directly on the reverse-engineering, protocol documentation, device matrix, and entity definitions maintained by **[@tomquist](https://github.com/tomquist)** and contributors.

If you discover a new Marstek device type, firmware threshold, broker migration rule, or telemetry/command field, please consider contributing it upstream as well so the entire Marstek community benefits:

- **[tomquist/hame-relay](https://github.com/tomquist/hame-relay)** — Cloud API discovery, device routing matrix (`src/device_matrix.ts`), and topic encryption (`src/topic.ts`). See [hame-relay CONTRIBUTING.md](https://github.com/tomquist/hame-relay/blob/main/CONTRIBUTING.md).
- **[tomquist/hm2mqtt](https://github.com/tomquist/hm2mqtt)** — Device payload parsers, transforms, entity definitions, and control commands (`src/device/`).
- **[tomquist/marsrelay](https://github.com/tomquist/marsrelay)** — Offline/local relay for Marstek batteries.
- **[tomquist/astrameter](https://github.com/tomquist/astrameter)** — Live grid meter emulation for Marstek batteries.
- **[tomquist/hmjs](https://github.com/tomquist/hmjs)** — Browser-based Bluetooth configuration tool for B2500 batteries.
