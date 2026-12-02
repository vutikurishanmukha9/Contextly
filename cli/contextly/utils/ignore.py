from functools import lru_cache
from pathlib import Path

from pathspec import GitIgnoreSpec
from pathspec.patterns import GitWildMatchPattern

from ..core.diagnostics import DiagnosticsContext
from .constants import ALWAYS_SKIP_DIRS, is_security_critical_dir, is_security_critical_file
from .exceptions import ValidationError
from .paths import resolve_source_file


class IgnoreEngine:
    """Apply repository ignore rules in root-to-leaf order."""

    def __init__(self, root_dir: Path, no_default_excludes: bool = False):
        self.root_dir = root_dir.absolute()
        self.root_dir_resolved = root_dir.resolve()
        self.no_default_excludes = no_default_excludes
        self.spec = self._build_spec()
        self._local_spec = lru_cache(maxsize=4096)(self._build_spec)
        self._parent_ignored = lru_cache(maxsize=4096)(self._directory_ignored)

    def _build_spec(self, directory: Path = Path(".")) -> GitIgnoreSpec:
        patterns = []
        if directory == Path(".") and not self.no_default_excludes:
            patterns.extend(GitWildMatchPattern(name + "/") for name in sorted(ALWAYS_SKIP_DIRS))
            patterns.extend(map(GitWildMatchPattern, ("*.egg-info", "/PROJECT_CONTEXT.md")))

        for filename in (".gitignore", ".contextlyignore"):
            path = self.root_dir / directory / filename
            try:
                if not path.is_file():
                    continue
                source = resolve_source_file(path, self.root_dir)
                with open(source, "rb") as file:
                    data = file.read()
                if data.startswith((b"\xff\xfe", b"\xfe\xff")):
                    lines = data.decode("utf-16").splitlines()
                else:
                    try:
                        lines = data.decode("utf-8-sig").splitlines()
                    except UnicodeDecodeError:
                        lines = data.decode("latin-1").splitlines()
            except (OSError, UnicodeError, ValidationError) as error:
                DiagnosticsContext().add_warning("IgnoreEngine", f"Could not read {path}: {error}")
                continue
            for line in lines:
                try:
                    patterns.append(GitWildMatchPattern(line))
                except ValueError as error:
                    DiagnosticsContext().add_warning("IgnoreEngine", f"Invalid rule in {path}: {error}")
        return GitIgnoreSpec(patterns)

    def _matches(self, relative: Path, is_directory: bool) -> bool:
        suffix = "/" if is_directory else ""
        ignored = bool(self.spec.check_file(relative.as_posix() + suffix).include)
        for parent in reversed(relative.parents):
            if parent == Path("."):
                continue
            local_path = relative.relative_to(parent).as_posix() + suffix
            match = self._local_spec(parent).check_file(local_path)
            if match.include is not None:
                ignored = match.include
        return ignored

    def _directory_ignored(self, relative: Path) -> bool:
        if relative == Path("."):
            return False
        return self._parent_ignored(relative.parent) or self._matches(relative, is_directory=True)

    def is_ignored(self, path: Path) -> bool:
        """Check a path and its parent directories without following ignore-file links outside the project."""
        try:
            if path.is_absolute():
                try:
                    relative = path.relative_to(self.root_dir)
                except ValueError:
                    relative = path.relative_to(self.root_dir_resolved)
            else:
                relative = path
        except ValueError:
            return True

        if relative == Path("."):
            return False
        if ".." in relative.parts or any(is_security_critical_dir(part) for part in relative.parts):
            return True
        if is_security_critical_file(relative.name):
            return True
        try:
            is_directory = (self.root_dir / relative).is_dir()
        except OSError:
            return True
        if is_directory:
            return self._parent_ignored(relative)
        return self._parent_ignored(relative.parent) or self._matches(relative, is_directory=False)
