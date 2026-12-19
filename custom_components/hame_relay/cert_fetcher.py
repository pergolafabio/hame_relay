"""Optional OCI registry certificate fetcher for Hame Relay.

Fetches `/app/certs/*` from a public `ghcr.io` container image using only the
standard OCI Distribution HTTP API and Python's `tarfile` (no Docker required).

This module is wired into integration setup behind `ENABLE_GHCR_CERT_FETCH`
(disabled by default while Option 1 release-zip bundling is active).
"""

from __future__ import annotations

import io
import logging
import tarfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import aiohttp

from .const import GHCR_CERT_IMAGE_REPO, GHCR_CERT_IMAGE_TAG

_LOGGER = logging.getLogger(__name__)

_GHCR_TOKEN_URL = "https://ghcr.io/token"
_GHCR_V2_BASE = "https://ghcr.io/v2"
_MANIFEST_ACCEPT = (
    "application/vnd.oci.image.index.v1+json, "
    "application/vnd.docker.distribution.manifest.list.v2+json, "
    "application/vnd.oci.image.manifest.v1+json, "
    "application/vnd.docker.distribution.manifest.v2+json"
)
_CERT_PREFIX = "app/certs/"
_MAX_CERT_LAYER_BYTES = 1_000_000  # Skip large runtime/base layers; certs layer is ~5 KB
_HTTP_TIMEOUT = aiohttp.ClientTimeout(total=30)


class CertFetchError(Exception):
    """Raised when certificates cannot be fetched or extracted from GHCR."""


def extract_certs_from_layer(blob: bytes, target_dir: Path) -> list[str]:
    """Extract regular files under `app/certs/` from a tar/tar.gz OCI layer blob."""
    extracted: list[str] = []
    try:
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:*") as tar:
            members = [
                m
                for m in tar.getmembers()
                if m.isfile() and m.name.lstrip("./").startswith(_CERT_PREFIX)
            ]
            if not members:
                return []

            target_dir.mkdir(parents=True, exist_ok=True)
            for member in members:
                rel = member.name.lstrip("./")[len(_CERT_PREFIX) :]
                # Only extract flat filenames directly inside app/certs/ (no traversal)
                if not rel or "/" in rel or "\\" in rel or rel in (".", ".."):
                    continue
                file_obj = tar.extractfile(member)
                if file_obj is None:
                    continue
                content = file_obj.read()
                (target_dir / rel).write_bytes(content)
                extracted.append(rel)
    except (tarfile.TarError, OSError) as err:
        raise CertFetchError(f"Failed to extract certificates from image layer: {err}") from err

    return extracted


def _select_platform_digest(manifest_index: dict[str, Any]) -> str | None:
    """Pick a linux/amd64 (or first runnable) manifest digest from an OCI index."""
    manifests = manifest_index.get("manifests")
    if not isinstance(manifests, list) or not manifests:
        return None

    for entry in manifests:
        platform = entry.get("platform") or {}
        if platform.get("os") == "linux" and platform.get("architecture") == "amd64":
            return str(entry["digest"])

    for entry in manifests:
        platform = entry.get("platform") or {}
        if platform.get("os") not in (None, "unknown") and entry.get("digest"):
            return str(entry["digest"])

    first = manifests[0].get("digest")
    return str(first) if first else None


async def async_fetch_certs_from_ghcr(
    session: aiohttp.ClientSession,
    target_dir: Path,
    *,
    repo: str = GHCR_CERT_IMAGE_REPO,
    tag: str = GHCR_CERT_IMAGE_TAG,
    run_in_executor: Callable[..., Awaitable[Any]] | None = None,
) -> list[str]:
    """Fetch Hame cloud certs from a public `ghcr.io` image into `target_dir`."""
    try:
        async with session.get(
            _GHCR_TOKEN_URL,
            params={"service": "ghcr.io", "scope": f"repository:{repo}:pull"},
            timeout=_HTTP_TIMEOUT,
        ) as resp:
            if resp.status >= 400:
                raise CertFetchError(f"GHCR token request failed: HTTP {resp.status}")
            token_data = await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, OSError, ValueError) as err:
        raise CertFetchError(f"GHCR token request failed: {err}") from err

    token = token_data.get("token")
    if not token:
        raise CertFetchError("GHCR token response did not contain a token")

    manifest_headers = {
        "Authorization": f"Bearer {token}",
        "Accept": _MANIFEST_ACCEPT,
    }
    blob_headers = {"Authorization": f"Bearer {token}"}

    try:
        async with session.get(
            f"{_GHCR_V2_BASE}/{repo}/manifests/{tag}",
            headers=manifest_headers,
            timeout=_HTTP_TIMEOUT,
        ) as resp:
            if resp.status >= 400:
                raise CertFetchError(f"GHCR manifest request failed: HTTP {resp.status}")
            manifest = await resp.json(content_type=None)

        if "manifests" in manifest:
            digest = _select_platform_digest(manifest)
            if not digest:
                raise CertFetchError("GHCR manifest index contained no usable platform manifest")
            async with session.get(
                f"{_GHCR_V2_BASE}/{repo}/manifests/{digest}",
                headers=manifest_headers,
                timeout=_HTTP_TIMEOUT,
            ) as resp:
                if resp.status >= 400:
                    raise CertFetchError(
                        f"GHCR platform manifest request failed: HTTP {resp.status}"
                    )
                manifest = await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, OSError, ValueError) as err:
        raise CertFetchError(f"GHCR manifest lookup failed: {err}") from err

    layers = manifest.get("layers")
    if not isinstance(layers, list) or not layers:
        raise CertFetchError("GHCR manifest contained no image layers")

    for layer in reversed(layers):
        size = layer.get("size", 0)
        digest = layer.get("digest")
        if not digest or (isinstance(size, int) and size > _MAX_CERT_LAYER_BYTES):
            continue

        try:
            async with session.get(
                f"{_GHCR_V2_BASE}/{repo}/blobs/{digest}",
                headers=blob_headers,
                timeout=_HTTP_TIMEOUT,
            ) as resp:
                if resp.status >= 400:
                    raise CertFetchError(f"GHCR layer download failed: HTTP {resp.status}")
                blob = await resp.read()
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise CertFetchError(f"GHCR layer download failed: {err}") from err

        if run_in_executor is not None:
            extracted = await run_in_executor(extract_certs_from_layer, blob, target_dir)
        else:
            extracted = extract_certs_from_layer(blob, target_dir)

        if extracted:
            _LOGGER.info(
                "Fetched %d Hame cloud certificate file(s) from ghcr.io/%s:%s into %s",
                len(extracted),
                repo,
                tag,
                target_dir,
            )
            return extracted

    raise CertFetchError(
        f"No certificate files found under '{_CERT_PREFIX}' in ghcr.io/{repo}:{tag}"
    )
