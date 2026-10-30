"""Content-addressed storage of original documents.

Files are stored once under their SHA-256 and never modified, so a stored key
always refers to exactly the bytes that were hashed at registration.
"""

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

_KEY = re.compile(r"^sha256/[0-9a-f]{2}/[0-9a-f]{64}\.pdf$")
_CHUNK = 1024 * 1024


class StoredFileTooLargeError(Exception):
    def __init__(self, limit: int) -> None:
        super().__init__(f"file exceeds {limit} bytes")
        self.limit = limit


@dataclass(frozen=True)
class StagedFile:
    """A file copied into the store's staging area and hashed, not yet committed."""

    path: Path
    sha256: str
    byte_size: int


class DocumentStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._staging = root / "staging"
        self._staging.mkdir(parents=True, exist_ok=True)

    def stage(self, source: BinaryIO, *, max_bytes: int) -> StagedFile:
        """Copy ``source`` into staging while hashing it; enforce the size limit while reading."""
        digest = hashlib.sha256()
        handle, name = tempfile.mkstemp(dir=self._staging, suffix=".pdf")
        path = Path(name)
        try:
            with os.fdopen(handle, "wb") as target:
                size = _copy_limited(source, target, digest, max_bytes)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return StagedFile(path=path, sha256=digest.hexdigest(), byte_size=size)

    def commit(self, staged: StagedFile) -> str:
        """Move a staged file to its content address and return the storage key."""
        key = f"sha256/{staged.sha256[:2]}/{staged.sha256}.pdf"
        destination = self.root / key
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            staged.path.unlink(missing_ok=True)  # identical bytes already stored
        else:
            os.replace(staged.path, destination)
            destination.chmod(0o440)
        return key

    def discard(self, staged: StagedFile) -> None:
        staged.path.unlink(missing_ok=True)

    def path(self, key: str) -> Path:
        if not _KEY.match(key):
            raise ValueError(f"invalid storage key: {key!r}")
        return self.root / key

    def copy_in(self, source: Path, *, max_bytes: int) -> StagedFile:
        with source.open("rb") as handle:
            return self.stage(handle, max_bytes=max_bytes)


def _copy_limited(
    source: BinaryIO, target: BinaryIO, digest: "hashlib._Hash", max_bytes: int
) -> int:
    size = 0
    while chunk := source.read(_CHUNK):
        size += len(chunk)
        if size > max_bytes:
            raise StoredFileTooLargeError(max_bytes)
        digest.update(chunk)
        target.write(chunk)
    return size
