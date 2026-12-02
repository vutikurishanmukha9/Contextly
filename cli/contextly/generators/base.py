from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional
from ..core.graph.insights import summarize_imports
from ..types.models import RepositoryIntelligence, RepositoryKnowledge
from ..utils.exceptions import ValidationError
from ..utils.ignore import IgnoreEngine
from ..utils.paths import resolve_source_file, safe_resolve

class BaseGenerator(ABC):
    """Abstract base class for LLM-specific context generators."""

    def __init__(self, root_dir: Path, intelligence: RepositoryIntelligence):
        self.root_dir = root_dir
        self.target_dir = root_dir
        self.intelligence = intelligence
        self.knowledge: Optional[RepositoryKnowledge] = None
        self.ignorer = IgnoreEngine(root_dir)
        
        from ..utils.config import load_config_model
        self.config = load_config_model(root_dir)
        self.max_tree_depth = self.config.depth_limits.generator_tree
        self.total_nodes = 0
        self._MAX_TOTAL_NODES = 2500

    def _get_readme_content(self) -> str:
        """Extracts content from root README.md if it exists."""
        readme_path = self.target_dir / "README.md"
        if readme_path.exists():
            try:
                source_path = resolve_source_file(readme_path, self.root_dir)
                with open(source_path, "r", encoding="utf-8") as f:
                    content = f.read(1001)
                    return content[:1000] + ("...\n[truncated]" if len(content) > 1000 else "")
            except (OSError, UnicodeDecodeError, ValidationError):
                pass
        return "No README.md found."

    def _generate_tree(self) -> str:
        """Generates a high-level ASCII directory tree."""
        tree = []
        self.total_nodes = 0
        
        def _controlled_walk(dir_path: Path, prefix: str = "", depth: int = 0):
            try:
                raw_items = list(dir_path.iterdir())
            except OSError:
                return
                
            classified = []
            for item in raw_items:
                if not self.ignorer.is_ignored(item):
                    try:
                        resolved = safe_resolve(item, self.root_dir)
                        if item.is_symlink() or self.ignorer.is_ignored(resolved):
                            continue
                        is_dir = item.is_dir()
                        classified.append((is_dir, item))
                    except (OSError, ValidationError):
                        pass
            
            # Sort: Directories first (not True -> False, False < True), then by case-insensitive name
            classified.sort(key=lambda item: (not item[0], item[1].name.casefold(), item[1].name))
            
            if not classified:
                return

            should_truncate = (depth == self.max_tree_depth)

            breadth_limit = getattr(self.config.depth_limits, 'max_tree_breadth', 50)
            if len(classified) > breadth_limit:
                has_truncated_breadth = True
                truncated_count = len(classified) - breadth_limit
                classified = classified[:breadth_limit]
            else:
                has_truncated_breadth = False
                truncated_count = 0

            for index, (is_dir, item) in enumerate(classified):
                if self.total_nodes >= self._MAX_TOTAL_NODES:
                    tree.append(f"{prefix}`-- ... (tree truncated due to massive scale)")
                    return
                self.total_nodes += 1
                
                is_last = (index == len(classified) - 1) and not has_truncated_breadth
                connector = "`-- " if is_last else "|-- "
                
                if is_dir:
                    tree.append(f"{prefix}{connector}{item.name}/")
                    extension = "    " if is_last else "|   "
                    if not should_truncate:
                        _controlled_walk(item, prefix + extension, depth + 1)
                    else:
                        try:
                            import os as _os
                            with _os.scandir(item) as it:
                                if any(True for _ in it):
                                    tree.append(f"{prefix}{extension}`-- ... (truncated)")
                        except OSError:
                            pass
                else:
                    tree.append(f"{prefix}{connector}{item.name}")

            if has_truncated_breadth:
                tree.append(f"{prefix}`-- ... ({truncated_count} more items)")
                        
        label = self.target_dir.relative_to(self.root_dir).as_posix()
        tree.append((self.root_dir.name if label == "." else label) + "/")
        _controlled_walk(self.target_dir)
        return "\n".join(tree)

    @abstractmethod
    def generate(self) -> str:
        """Composes the final document format optimized for a specific LLM."""
        pass

    def _graph_overview(self) -> dict:
        if self.knowledge is None:
            return {}
        entry_points, hubs = summarize_imports(self.knowledge.graph)
        return {
            "scope": self.knowledge.scope,
            "architecture_pattern": self.knowledge.architecture.primary_pattern.name,
            "domains": sorted({domain.name for domain in self.knowledge.domains})[:15],
            "likely_entry_points": [node.path for node in entry_points[:10]],
            "import_hubs": [{"file": node.path, "importers": count} for node, count in hubs[:10]],
        }
