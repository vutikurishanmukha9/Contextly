from dataclasses import dataclass, field
from pathlib import Path
import re
import subprocess
from typing import Optional

from ...utils.exceptions import ContextlyError


@dataclass
class ChangedFile:
    path: str
    status: str
    ranges: list[tuple[int, int]] = field(default_factory=list)
    previous_path: Optional[str] = None


_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_ESCAPE = re.compile(rb'\\([0-7]{3}|.)')
_ESCAPES = {b"t": b"\t", b"n": b"\n", b"r": b"\r", b"b": b"\b", b"f": b"\f", b"v": b"\v", b"a": b"\a"}


def _git(root: Path, *args: str) -> bytes:
    try:
        result = subprocess.run(
            ["git", "-c", "core.quotePath=false", *args], cwd=root,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ContextlyError(f"Could not read local Git changes: {error}") from error
    if result.returncode:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise ContextlyError(f"Could not read local Git changes: {message}")
    return result.stdout


def _decode_path(value: bytes) -> str:
    if value.startswith(b'"') and value.endswith(b'"'):
        def unescape(match):
            escaped = match.group(1)
            return bytes([int(escaped, 8)]) if len(escaped) == 3 else _ESCAPES.get(escaped, escaped)
        value = _ESCAPE.sub(unescape, value[1:-1])
    return value.decode("utf-8", errors="surrogateescape")


def collect_changes(root: Path, base: str) -> tuple[str, list[ChangedFile]]:
    """Compare a local commit with the working tree, including untracked files."""
    commit = _git(root, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").strip().decode("ascii")
    flags = ("diff", "--no-ext-diff", "--no-textconv", "--no-color", "--find-renames", "--relative")
    entries = iter(_git(root, *flags, "--name-status", "-z", commit, "--", ".").rstrip(b"\0").split(b"\0"))
    changes = {}
    for status in entries:
        if not status:
            continue
        change = status[:1].decode("ascii")
        path = next(entries).decode("utf-8", errors="surrogateescape")
        previous = None
        if change in {"R", "C"}:
            previous, path = path, next(entries).decode("utf-8", errors="surrogateescape")
        changes[path] = ChangedFile(path=path, status=change, previous_path=previous)

    current = None
    for line in _git(root, *flags, "--unified=0", "--src-prefix=a/", "--dst-prefix=b/", commit, "--", ".").splitlines():
        if line.startswith(b"diff --git "):
            current = None
        elif line.startswith(b"+++ "):
            path = _decode_path(line[4:].removesuffix(b"\t"))
            current = changes.get(path.removeprefix("b/")) if path.startswith("b/") else None
        elif current is not None and line.startswith(b"@@ "):
            match = _HUNK.match(line.decode("ascii", errors="replace"))
            if match:
                start = max(1, int(match[1]))
                count = int(match[2]) if match[2] is not None else 1
                current.ranges.append((start, start + max(0, count - 1)))

    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", ".")
    for name in untracked.split(b"\0"):
        if name:
            path = name.decode("utf-8", errors="surrogateescape")
            changes.setdefault(path, ChangedFile(path=path, status="A"))
    return commit, sorted(changes.values(), key=lambda change: change.path)
