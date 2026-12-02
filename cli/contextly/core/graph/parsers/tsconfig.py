import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ...diagnostics import DiagnosticsContext
from ....utils.exceptions import ValidationError
from ....utils.paths import resolve_source_file

_MAX_CONFIG_BYTES = 500 * 1024
_MODULE_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs")
_JSON_STRING = r'"(?:\\.|[^"\\])*"'
_JSONC = re.compile(rf"({_JSON_STRING})|//[^\r\n]*|/\*.*?\*/|,\s*(?=[\]}}])", re.DOTALL)


@dataclass
class _CompilerOptions:
    base_url: Optional[Path] = None
    paths_root: Optional[Path] = None
    paths: dict[str, list[str]] = field(default_factory=dict)


class TypeScriptConfigResolver:
    """Resolve local imports against the importing file's nearest tsconfig."""

    def __init__(self):
        self._config_cache = {}

    def _read_config(self, config_path: Path, root: Path) -> dict:
        source = resolve_source_file(config_path, root)
        stat = source.stat()
        fingerprint = (source, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        cached = self._config_cache.get(config_path)
        if cached and cached[0] == fingerprint:
            return cached[1]
        try:
            with source.open("rb") as config:
                data = config.read(_MAX_CONFIG_BYTES + 1)
            if len(data) > _MAX_CONFIG_BYTES:
                raise ValueError("File exceeds 500KB size limit")
            text = data.decode("utf-8-sig")
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                # Remove comments before trailing commas because comments can sit between them.
                clean = re.sub(rf"({_JSON_STRING})|//[^\r\n]*|/\*.*?\*/", lambda m: m.group(1) or "", text, flags=re.DOTALL)
                parsed = json.loads(_JSONC.sub(lambda m: m.group(1) or "", clean))
            if not isinstance(parsed, dict):
                raise ValueError("Expected a configuration object")
        except (OSError, ValueError) as error:
            DiagnosticsContext().add_warning("TypeScriptParser", f"Could not read {config_path}: {error}")
            parsed = {}
        if len(self._config_cache) >= 512:
            self._config_cache.clear()
        self._config_cache[config_path] = (fingerprint, parsed)
        return parsed

    def _load_options(self, config_path: Path, root: Path, seen: frozenset[Path] = frozenset()) -> _CompilerOptions:
        config_path = Path(os.path.abspath(config_path))
        if config_path in seen or len(seen) >= 32:
            return _CompilerOptions()
        try:
            config = self._read_config(config_path, root)
        except (OSError, ValidationError):
            return _CompilerOptions()

        options = _CompilerOptions()
        parents = config.get("extends", [])
        if isinstance(parents, str):
            parents = [parents]
        if isinstance(parents, list):
            for parent in parents:
                if isinstance(parent, str) and parent.startswith("."):
                    source = config_path.parent / parent
                    if not source.suffix:
                        source = source.with_suffix(".json")
                    parent_options = self._load_options(source, root, seen | {config_path})
                    if parent_options.base_url is not None:
                        options.base_url = parent_options.base_url
                    if parent_options.paths_root is not None:
                        options.paths_root = parent_options.paths_root
                        options.paths = parent_options.paths

        compiler = config.get("compilerOptions")
        if isinstance(compiler, dict):
            base_url = compiler.get("baseUrl")
            if isinstance(base_url, str):
                options.base_url = config_path.parent / base_url
            paths = compiler.get("paths")
            if isinstance(paths, dict):
                options.paths = {
                    alias: [target for target in values if isinstance(target, str)]
                    for alias, values in paths.items()
                    if isinstance(values, list) and alias.count("*") <= 1
                }
                options.paths_root = options.base_url or config_path.parent
        return options

    def options_for(self, source: Path, root: Path) -> _CompilerOptions:
        source_dir = source.parent
        if not source_dir.is_relative_to(root):
            return _CompilerOptions()
        for directory in (source_dir, *source_dir.parents):
            if not directory.is_relative_to(root):
                break
            config = directory / "tsconfig.json"
            if config.is_file():
                return self._load_options(config, root)
        return _CompilerOptions()

    @staticmethod
    def _local_path(candidate: Path, root: Path) -> Optional[Path]:
        local = Path(os.path.abspath(candidate))
        return local if local.is_relative_to(root) else None

    @staticmethod
    def _module_exists(candidate: Path) -> bool:
        return (
            candidate.is_file()
            or any(Path(str(candidate) + suffix).is_file() for suffix in _MODULE_EXTENSIONS)
            or any((candidate / ("index" + suffix)).is_file() for suffix in _MODULE_EXTENSIONS)
        )

    def resolve(self, module: str, source: Path, root: Path, options: _CompilerOptions) -> str:
        if module.startswith(("./", "../")):
            candidate = self._local_path(source.parent / module, root)
            return candidate.relative_to(root).as_posix() if candidate is not None else module

        match = module if module in options.paths else None
        wildcard = ""
        if match is None:
            longest_prefix = -1
            for alias in options.paths:
                if "*" not in alias:
                    continue
                prefix, suffix = alias.split("*")
                if (
                    len(prefix) > longest_prefix
                    and len(module) >= len(prefix) + len(suffix)
                    and module.startswith(prefix)
                    and module.endswith(suffix)
                ):
                    match = alias
                    wildcard = module[len(prefix):len(module) - len(suffix)]
                    longest_prefix = len(prefix)
        if match is not None and options.paths_root is not None:
            first = None
            for target in options.paths[match]:
                candidate = self._local_path(options.paths_root / target.replace("*", wildcard), root)
                if candidate is None:
                    continue
                first = first or candidate
                if self._module_exists(candidate):
                    return candidate.relative_to(root).as_posix()
            if first is not None:
                return first.relative_to(root).as_posix()

        if options.base_url is not None:
            candidate = self._local_path(options.base_url / module, root)
            if candidate is not None and self._module_exists(candidate):
                return candidate.relative_to(root).as_posix()
        return module
