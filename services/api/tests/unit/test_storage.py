import hashlib
import io
from pathlib import Path

import pytest

from finura.ingestion.storage import DocumentStore, StoredFileTooLargeError


def test_stage_hashes_and_commit_is_content_addressed(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    content = b"%PDF-1.7 synthetic bytes"
    staged = store.stage(io.BytesIO(content), max_bytes=1024)
    assert staged.sha256 == hashlib.sha256(content).hexdigest()
    assert staged.byte_size == len(content)
    key = store.commit(staged)
    assert key == f"sha256/{staged.sha256[:2]}/{staged.sha256}.pdf"
    assert store.path(key).read_bytes() == content
    assert not staged.path.exists()


def test_committing_identical_bytes_twice_keeps_one_file(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    keys = {store.commit(store.stage(io.BytesIO(b"same"), max_bytes=10)) for _ in range(2)}
    assert len(keys) == 1
    assert list((tmp_path / "staging").iterdir()) == []


def test_size_limit_is_enforced_while_reading(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    with pytest.raises(StoredFileTooLargeError):
        store.stage(io.BytesIO(b"x" * 2048), max_bytes=1024)
    assert list((tmp_path / "staging").iterdir()) == []  # nothing left behind


@pytest.mark.parametrize("key", ["../../etc/passwd", "sha256/aa/../../x.pdf", "/abs.pdf"])
def test_storage_keys_cannot_escape_the_store(tmp_path: Path, key: str) -> None:
    with pytest.raises(ValueError, match="invalid storage key"):
        DocumentStore(tmp_path).path(key)
