import hashlib
import io
from pathlib import Path

import pytest

from finura.core.security import PrincipalConfig, Role, authenticate, generate_token, hash_token
from finura.ingestion.storage import DocumentStore, StoredFileTooLargeError

# --- tokens -----------------------------------------------------------------


def _principal(name: str, token: str, *roles: Role) -> PrincipalConfig:
    return PrincipalConfig(name=name, token_sha256=hash_token(token), roles=frozenset(roles))


def test_valid_token_authenticates_with_its_roles() -> None:
    token = generate_token()
    principals = [_principal("other", "x"), _principal("analyst", token, Role.REVIEW)]
    principal = authenticate(token, principals)
    assert principal is not None
    assert principal.name == "analyst"
    assert principal.roles == frozenset({Role.REVIEW})
    assert principal.actor == "api:analyst"


@pytest.mark.parametrize("token", ["", "wrong", "TEST-TOKEN"])
def test_invalid_token_is_rejected(token: str) -> None:
    assert authenticate(token, [_principal("analyst", "test-token", Role.REVIEW)]) is None


def test_no_principals_means_no_access() -> None:
    assert authenticate("anything", []) is None


def test_tokens_are_random_and_long() -> None:
    assert len({generate_token() for _ in range(20)}) == 20
    assert len(generate_token()) >= 40


# --- storage ----------------------------------------------------------------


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
