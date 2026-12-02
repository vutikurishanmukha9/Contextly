from pathlib import Path
from typing import List, Optional, Tuple

from ...utils.ignore import IgnoreEngine
from ...utils.exceptions import ValidationError
from ...utils.paths import resolve_source_file

class InspectorEngine:
    def __init__(self, root_dir: Path, no_default_excludes: bool = False):
        self.root_dir = root_dir
        self.ignorer = IgnoreEngine(root_dir, no_default_excludes=no_default_excludes)

    def inspect(self, target_dir: Optional[Path] = None) -> List[Tuple[int, Path]]:
        """
        Returns a list of (size_in_bytes, file_path) sorted by size descending.
        """
        import os
        file_sizes = []
        for root, dirs, files in os.walk(target_dir or self.root_dir, followlinks=False):
            root_path = Path(root)
            
            # Prune ignored directories in-place
            dirs[:] = [d for d in dirs if not self.ignorer.is_ignored(root_path / d)]
            
            for f in files:
                file_path = root_path / f
                if self.ignorer.is_ignored(file_path):
                    continue
                try:
                    resolved = resolve_source_file(file_path, self.root_dir)
                    if self.ignorer.is_ignored(resolved):
                        continue
                    size = resolved.stat().st_size
                    file_sizes.append((size, file_path))
                except (ValidationError, OSError):
                    pass
                    
        file_sizes.sort(key=lambda item: (-item[0], item[1].as_posix()))
        return file_sizes
