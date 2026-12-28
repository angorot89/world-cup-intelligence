import asyncio
from pathlib import Path

import pytest

from app.ingestion.archive import FileRawObjectArchive
from app.ingestion.hashing import canonical_json_bytes, sha256_bytes


def test_canonical_json_is_order_independent() -> None:
    first = canonical_json_bytes({"team": "England", "score": {"b": 1, "a": 2}})
    second = canonical_json_bytes({"score": {"a": 2, "b": 1}, "team": "England"})

    assert first == second
    assert sha256_bytes(first) == sha256_bytes(second)


@pytest.mark.asyncio
async def test_local_raw_store_is_content_addressed_and_idempotent(tmp_path: Path) -> None:
    body = b'{"Results":[]}'
    digest = sha256_bytes(body)
    store = FileRawObjectArchive(tmp_path / "raw")

    first = await store.put_if_absent(digest, body)
    second = await store.put_if_absent(digest, body)

    assert first.storage_uri == second.storage_uri
    assert first.created is True
    assert second.created is False
    stored = await asyncio.to_thread(Path(first.storage_uri.removeprefix("file://")).read_bytes)
    assert stored == body


@pytest.mark.asyncio
async def test_local_raw_store_rejects_invalid_digest(tmp_path: Path) -> None:
    store = FileRawObjectArchive(tmp_path / "raw")

    with pytest.raises(ValueError, match="SHA-256"):
        await store.put_if_absent("invalid", b"x")
