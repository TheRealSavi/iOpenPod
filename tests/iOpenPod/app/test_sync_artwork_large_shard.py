"""An unreadable cover shard above the append threshold keeps regenerate-all working."""

from pathlib import Path
from typing import Any

import pytest
import tests.iOpenPod.app.test_sync_artwork_regeneration as base_test

from iPodDB.library.writing import WriteTarget
from storage import FilesystemSession, StorageOperationError


def test_unreadable_large_shard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    defaults = dict(WriteTarget.__init__.__kwdefaults__ or {})
    defaults["append_shard_bytes"] = 4 * 1024 * 1024
    monkeypatch.setattr(WriteTarget.__init__, "__kwdefaults__", defaults)
    real_build: Any = base_test.build_device  # type: ignore[attr-defined]

    def build(tmp: Path) -> Any:
        device = real_build(tmp)
        thumb = next((device.root / "iPod_Control/Artwork").glob("*.ithmb"))
        with thumb.open("ab") as fh:
            fh.write(bytes(5 * 1024 * 1024))
        name = thumb.name
        native_fp = FilesystemSession.fingerprint

        def fp(self: FilesystemSession, path: Any, **kw: Any) -> Any:
            if path.name == name:
                raise StorageOperationError("Thumbnail is unreadable (fingerprint)")
            return native_fp(self, path, **kw)

        monkeypatch.setattr(FilesystemSession, "fingerprint", fp)
        return device

    monkeypatch.setattr(base_test, "build_device", build)
    base_test.test_sync_regenerates_all_supplied_covers_to_fresh_verified_shards(
        tmp_path, monkeypatch, "unreadable"
    )
