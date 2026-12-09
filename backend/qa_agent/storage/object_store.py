"""Object storage for evidence and exported reports.

A local folder today; an S3-compatible bucket later, behind the same Protocol. The
database keeps only the address and a SHA-256 hash, so a file that is changed behind
our back is detected when it is read.
"""

import hashlib
from pathlib import Path
from typing import Protocol


class IntegrityError(Exception):
    """The stored file no longer matches the hash recorded when it was saved."""


class ObjectStore(Protocol):
    def put(self, key: str, content: bytes) -> str:
        """Store ``content`` and return its address."""
        ...

    def get(self, uri: str) -> bytes: ...


class LocalObjectStore:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self._root / key).resolve()
        if self._root not in path.parents:  # a key like "../../x" must never escape the root
            raise ValueError("object key escapes the storage root")
        return path

    def put(self, key: str, content: bytes) -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return f"local://{key}"

    def get(self, uri: str) -> bytes:
        return self._path(uri.removeprefix("local://")).read_bytes()


def read_verified(store: ObjectStore, uri: str, expected_sha256: str) -> bytes:
    content = store.get(uri)
    if hashlib.sha256(content).hexdigest() != expected_sha256:
        raise IntegrityError(f"{uri} does not match its recorded hash")
    return content
