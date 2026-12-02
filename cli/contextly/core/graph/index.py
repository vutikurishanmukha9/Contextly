from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from pydantic import ValidationError as ModelValidationError

from ...utils.constants import is_security_critical_dir, is_security_critical_file, is_skippable
from ...utils.exceptions import ValidationError
from ...utils.paths import resolve_source_file, safe_resolve
from ...utils.walker import RepoWalker
from .parsers.base import ParsedFileDTO

_INDEX_VERSION = "symbol-dto-1"
_PYTHON = {".py", ".pyw"}


def source_digest(path: Path, root: Path, max_bytes: int) -> str:
    try:
        source = resolve_source_file(path, root)
        with source.open("rb") as stream:
            content = stream.read(max_bytes + 1)
        if len(content) <= max_bytes:
            return hashlib.sha256(content).hexdigest()
    except (OSError, ValidationError):
        pass
    return ""


def _resolver_context(root: Path, no_default_excludes: bool) -> str:
    """Hash resolver inputs, including lookup candidates outside the selected target."""
    digest = hashlib.sha256()
    def skip(path: Path) -> bool:
        return (
            is_security_critical_dir(path.name) or is_security_critical_file(path.name)
            or (not no_default_excludes and is_skippable(path))
        )

    for directory, dirs, files in RepoWalker(root, skip_predicate=skip).walk():
        dirs.sort()
        for name in sorted(files):
            path = Path(directory) / name
            if path == root / "PROJECT_CONTEXT.md":
                continue
            digest.update(path.relative_to(root).as_posix().encode("utf-8", "surrogatepass") + b"\0")
            if path.suffix.lower() in {".json", ".jsonc"}:
                digest.update(source_digest(path, root, 500 * 1024).encode())
            digest.update(b"\0")
    return digest.hexdigest()


class ParseIndex:
    """Cache validated parser results. SQLite serializes simultaneous writers."""

    def __init__(
        self, root: Path, file_paths: list[str], max_bytes: int, *, no_default_excludes: bool,
    ):
        database = safe_resolve(root / ".contextly" / "parse-index.sqlite3", root)
        try:
            descriptor = os.open(database, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(descriptor)
        self._db = sqlite3.connect(database, timeout=2)
        try:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS parsed ("
                "path TEXT PRIMARY KEY, key TEXT NOT NULL, dto TEXT NOT NULL)"
            )
        except sqlite3.Error:
            self._db.close()
            raise
        self.root = root
        self.max_bytes = max_bytes
        self._pending = []
        versions = []
        for package in ("tree-sitter", "tree-sitter-languages", "charset-normalizer"):
            try:
                versions.append(version(package))
            except PackageNotFoundError:
                versions.append("-")
        # The read-side size check applies each command's limit before a lookup.
        self._prefix = ":".join([_INDEX_VERSION, str(sys.version_info[:2]), *versions])
        self._js_context = (
            _resolver_context(root, no_default_excludes)
            if any(Path(path).suffix.lower() not in _PYTHON for path in file_paths) else ""
        )

    def read(self, path: str) -> tuple[ParsedFileDTO | None, str]:
        digest = source_digest(self.root / path, self.root, self.max_bytes)
        if not digest:
            return None, ""
        suffix = Path(path).suffix.lower()
        context = self._js_context if suffix not in _PYTHON else ""
        key = ":".join([self._prefix, context, digest])
        try:
            row = self._db.execute("SELECT dto FROM parsed WHERE path = ? AND key = ?", (path, key)).fetchone()
            if row:
                dto = ParsedFileDTO.model_validate_json(row[0])
                if dto.file_path == path and dto.content_hash == digest and not dto.error:
                    return dto, key
        except (sqlite3.Error, ModelValidationError):
            pass
        return None, key

    def remember(self, dto: ParsedFileDTO, key: str) -> None:
        if key and dto.content_hash and key.endswith(":" + dto.content_hash):
            self._pending.append((dto.file_path, key, dto.model_dump_json()))
            if len(self._pending) >= 128:
                self._flush()

    def _flush(self) -> None:
        if not self._pending:
            return
        try:
            with self._db:
                self._db.executemany(
                    "INSERT INTO parsed VALUES (?, ?, ?) ON CONFLICT(path) DO UPDATE SET "
                    "key = excluded.key, dto = excluded.dto",
                    self._pending,
                )
        except sqlite3.Error:
            pass
        finally:
            self._pending.clear()

    def close(self) -> None:
        try:
            self._flush()
        finally:
            self._db.close()
