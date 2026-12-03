"""Private evidence storage. Supabase Storage in production, memory in tests.

The service-role key stays on the server; browsers only receive short-lived
signed URLs issued after an authorization check.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Protocol

from app.core.config import get_settings
from app.core.exceptions import AppError

logger = logging.getLogger(__name__)


class StorageUnavailableError(AppError):
    status_code = 503
    code = "STORAGE_UNAVAILABLE"

    def __init__(self, message: str = "Your report could not be saved right now. Please try again.") -> None:
        super().__init__(message=message)


class EvidenceStore(Protocol):
    async def upload(self, path: str, data: bytes, content_type: str) -> None: ...
    async def download(self, path: str) -> bytes: ...
    async def delete(self, paths: list[str]) -> None: ...
    async def signed_url(self, path: str, ttl_seconds: int) -> str: ...


class SupabaseEvidenceStore:
    def __init__(self) -> None:
        self._bucket_ready = False
        self._lock = asyncio.Lock()

    def _bucket(self):
        from app.integrations.storage import get_supabase_client

        return get_supabase_client().storage.from_(get_settings().EVIDENCE_BUCKET)

    async def _ensure_bucket(self) -> None:
        if self._bucket_ready:
            return
        async with self._lock:
            if self._bucket_ready:
                return
            # Direct REST call: the pinned storage3 SDK cannot parse newer bucket
            # metadata fields, so bucket checks bypass it.
            import httpx

            settings = get_settings()
            name = settings.EVIDENCE_BUCKET
            base = settings.SUPABASE_URL.rstrip("/") + "/storage/v1/bucket"
            key = settings.supabase_service_key
            headers = {"Authorization": f"Bearer {key}", "apikey": key}
            async with httpx.AsyncClient(timeout=15) as client:
                found = await client.get(f"{base}/{name}", headers=headers)
                if found.status_code == 200:
                    if found.json().get("public"):
                        raise StorageUnavailableError("The evidence bucket must be private.")
                else:
                    created = await client.post(base, headers=headers, json={"id": name, "name": name, "public": False})
                    if created.status_code not in (200, 201):
                        raise StorageUnavailableError()
            self._bucket_ready = True

    async def upload(self, path: str, data: bytes, content_type: str) -> None:
        await self._ensure_bucket()
        await asyncio.to_thread(
            self._bucket().upload, path, data, {"content-type": content_type, "upsert": "false"}
        )

    async def download(self, path: str) -> bytes:
        await self._ensure_bucket()
        return await asyncio.to_thread(self._bucket().download, path)

    async def delete(self, paths: list[str]) -> None:
        if paths:
            await self._ensure_bucket()
            await asyncio.to_thread(self._bucket().remove, paths)

    async def signed_url(self, path: str, ttl_seconds: int) -> str:
        await self._ensure_bucket()
        result = await asyncio.to_thread(self._bucket().create_signed_url, path, ttl_seconds)
        url = result.get("signedURL") or result.get("signedUrl")
        if not url:
            raise StorageUnavailableError("The evidence link could not be created.")
        return url


class MemoryEvidenceStore:
    """In-memory store for isolated tests."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.fail_uploads_after: int | None = None
        self.uploads = 0

    async def upload(self, path: str, data: bytes, content_type: str) -> None:
        if self.fail_uploads_after is not None and self.uploads >= self.fail_uploads_after:
            raise RuntimeError("simulated storage failure")
        self.uploads += 1
        self.objects[path] = (data, content_type)

    async def download(self, path: str) -> bytes:
        return self.objects[path][0]

    async def delete(self, paths: list[str]) -> None:
        for path in paths:
            self.objects.pop(path, None)

    async def signed_url(self, path: str, ttl_seconds: int) -> str:
        return f"https://storage.test/signed/{path}?ttl={ttl_seconds}"


_store: EvidenceStore | None = None


def get_evidence_store() -> EvidenceStore:
    global _store
    if _store is None:
        _store = SupabaseEvidenceStore()
    return _store
