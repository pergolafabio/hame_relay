"""Tests for the optional GHCR OCI certificate fetcher."""

from __future__ import annotations

import asyncio
import importlib
import io
import sys
import tarfile
import types
from pathlib import Path
from typing import Any, Self

import pytest

_PKG_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "hame_relay"


def _load_modules():
    if "hame_relay_unit" not in sys.modules:
        pkg = types.ModuleType("hame_relay_unit")
        pkg.__path__ = [str(_PKG_DIR)]
        sys.modules["hame_relay_unit"] = pkg
    const = importlib.import_module("hame_relay_unit.const")
    cert_fetcher = importlib.import_module("hame_relay_unit.cert_fetcher")
    return const, cert_fetcher


const, cert_fetcher = _load_modules()


def _make_tar_gz(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class _FakeResponse:
    def __init__(self, status: int = 200, json_data: Any = None, raw_bytes: bytes = b"") -> None:
        self.status = status
        self._json_data = json_data
        self._raw_bytes = raw_bytes

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def json(self, content_type=None) -> Any:
        return self._json_data

    async def read(self) -> bytes:
        return self._raw_bytes


class _FakeSession:
    def __init__(self, routes: dict[str, _FakeResponse]) -> None:
        self._routes = routes
        self.requested_urls: list[str] = []

    def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.requested_urls.append(url)
        return self._routes[url]


def test_ghcr_cert_fetch_enabled_by_default():
    assert const.ENABLE_GHCR_CERT_FETCH is True
    assert const.GHCR_CERT_IMAGE_REPO == "pergolafabio/hame-relay-certs"
    assert const.GHCR_CERT_IMAGE_TAG == "latest"


def test_extract_certs_from_layer(tmp_path: Path):
    blob = _make_tar_gz(
        {
            "app/certs/ca.crt": b"CA_DATA",
            "./app/certs/hame-2025.crt": b"CERT25_DATA",
            "app/certs/nested/ignored.crt": b"NESTED",
            "app/brokers.json": b"{}",
        }
    )

    extracted = cert_fetcher.extract_certs_from_layer(blob, tmp_path)
    assert set(extracted) == {"ca.crt", "hame-2025.crt"}
    assert (tmp_path / "ca.crt").read_bytes() == b"CA_DATA"
    assert (tmp_path / "hame-2025.crt").read_bytes() == b"CERT25_DATA"
    assert not (tmp_path / "brokers.json").exists()
    assert not (tmp_path / "nested").exists()


def test_async_fetch_certs_from_ghcr_skips_large_layers(tmp_path: Path):
    cert_layer = _make_tar_gz(
        {
            "app/certs/ca.crt": b"CA_PEM",
            "app/certs/hame-2024-url": b"mqtts://example.com:8883",
        }
    )
    empty_top_layer = _make_tar_gz({"app/marker.txt": b"hi"})

    routes = {
        "https://ghcr.io/token": _FakeResponse(json_data={"token": "anon-tok"}),
        "https://ghcr.io/v2/tomquist/hame-relay/manifests/latest": _FakeResponse(
            json_data={
                "manifests": [
                    {
                        "digest": "sha256:arm64manifest",
                        "platform": {"os": "linux", "architecture": "arm64"},
                    },
                    {
                        "digest": "sha256:amd64manifest",
                        "platform": {"os": "linux", "architecture": "amd64"},
                    },
                ]
            }
        ),
        "https://ghcr.io/v2/tomquist/hame-relay/manifests/sha256:amd64manifest": _FakeResponse(
            json_data={
                "layers": [
                    {"digest": "sha256:hugebase", "size": 56_000_000},
                    {"digest": "sha256:certlayer", "size": len(cert_layer)},
                    {"digest": "sha256:toplayer", "size": len(empty_top_layer)},
                ]
            }
        ),
        "https://ghcr.io/v2/tomquist/hame-relay/blobs/sha256:toplayer": _FakeResponse(
            raw_bytes=empty_top_layer
        ),
        "https://ghcr.io/v2/tomquist/hame-relay/blobs/sha256:certlayer": _FakeResponse(
            raw_bytes=cert_layer
        ),
    }

    session = _FakeSession(routes)
    extracted = asyncio.run(
        cert_fetcher.async_fetch_certs_from_ghcr(
            session, tmp_path, repo="tomquist/hame-relay"
        )
    )

    assert set(extracted) == {"ca.crt", "hame-2024-url"}
    assert (tmp_path / "ca.crt").read_bytes() == b"CA_PEM"
    assert (tmp_path / "hame-2024-url").read_bytes() == b"mqtts://example.com:8883"
    # Huge base layer must never be requested
    assert (
        "https://ghcr.io/v2/tomquist/hame-relay/blobs/sha256:hugebase"
        not in session.requested_urls
    )


def test_async_fetch_certs_from_single_arch_scratch_image(tmp_path: Path):
    cert_layer = _make_tar_gz(
        {
            "app/certs/ca.crt": b"CA_SCRATCH",
            "app/certs/hame-2025.crt": b"CERT25_SCRATCH",
        }
    )
    routes = {
        "https://ghcr.io/token": _FakeResponse(json_data={"token": "anon-tok"}),
        "https://ghcr.io/v2/pergolafabio/hame-relay-certs/manifests/latest": _FakeResponse(
            json_data={
                "layers": [{"digest": "sha256:scratchlayer", "size": len(cert_layer)}]
            }
        ),
        "https://ghcr.io/v2/pergolafabio/hame-relay-certs/blobs/sha256:scratchlayer": _FakeResponse(
            raw_bytes=cert_layer
        ),
    }

    session = _FakeSession(routes)
    extracted = asyncio.run(
        cert_fetcher.async_fetch_certs_from_ghcr(session, tmp_path)
    )
    assert set(extracted) == {"ca.crt", "hame-2025.crt"}
    assert (tmp_path / "ca.crt").read_bytes() == b"CA_SCRATCH"


def test_async_fetch_certs_from_ghcr_raises_when_missing(tmp_path: Path):
    empty_layer = _make_tar_gz({"app/other.txt": b"nothing"})
    routes = {
        "https://ghcr.io/token": _FakeResponse(json_data={"token": "anon-tok"}),
        "https://ghcr.io/v2/pergolafabio/hame-relay-certs/manifests/latest": _FakeResponse(
            json_data={
                "layers": [{"digest": "sha256:onlylayer", "size": len(empty_layer)}]
            }
        ),
        "https://ghcr.io/v2/pergolafabio/hame-relay-certs/blobs/sha256:onlylayer": _FakeResponse(
            raw_bytes=empty_layer
        ),
    }

    session = _FakeSession(routes)
    with pytest.raises(cert_fetcher.CertFetchError):
        asyncio.run(cert_fetcher.async_fetch_certs_from_ghcr(session, tmp_path))
