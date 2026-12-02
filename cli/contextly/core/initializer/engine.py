import yaml
from pathlib import Path
from ...scanners.dependencies import DependencyScanner
from ...scanners.framework import FrameworkScanner
from ...utils.constants import is_skippable
from ...utils.exceptions import ContextlyError, ValidationError
from ...utils.io import atomic_write
from ...utils.paths import resolve_source_file, safe_resolve
from ...utils.walker import RepoWalker

class InitEngine:
    def __init__(self, root_dir: Path):
        self.root_dir = root_dir

    def detect_stack(self) -> dict:
        """Detects languages, frameworks, and directories in the repository."""
        detected = {"languages": [], "frameworks": [], "profiles": {}}
        
        manifests = {
            "pyproject.toml": "Python",
            "requirements.txt": "Python",
            "Pipfile": "Python",
            "package.json": "TypeScript/JavaScript",
            "Cargo.toml": "Rust",
            "go.mod": "Go",
        }
        manifest_paths = []
        walker = RepoWalker(self.root_dir, max_depth=4, skip_predicate=is_skippable)
        for directory, _, names in walker.walk():
            for name in sorted(manifests.keys() & set(names)):
                try:
                    manifest = resolve_source_file(Path(directory) / name, self.root_dir)
                except (OSError, ValidationError):
                    continue
                manifest_paths.append(manifest.relative_to(self.root_dir.resolve()).as_posix())
                language = manifests[name]
                if language not in detected["languages"]:
                    detected["languages"].append(language)
        detected["languages"].sort()
        dependencies = DependencyScanner().scan(self.root_dir, sorted(set(manifest_paths)))
        frameworks = FrameworkScanner().scan(self.root_dir, deps=dependencies)
        detected["frameworks"] = frameworks.frontend + frameworks.backend
        if "vite" in dependencies.npm:
            detected["frameworks"].append("Vite")

        # Discover existing directory profiles
        profiles = {}
        candidate_dirs = {
            "frontend": ["frontend", "client", "ui", "web"],
            "backend": ["backend", "server", "api", "cli"],
            "core": ["src", "lib", "core", "pkg"],
            "tests": ["tests", "test", "__tests__", "spec"]
        }
        for profile_name, options in candidate_dirs.items():
            for opt in options:
                p = self.root_dir / opt
                if p.exists() and p.is_dir():
                    profiles[profile_name] = [opt]
                    break
                    
        detected["profiles"] = profiles
        return detected

    def initialize(self, force: bool = False) -> bool:
        """
        Initializes Contextly config.
        Returns True if initialized successfully, False if already initialized.
        Raises ContextlyError on IO errors.
        """
        target_dir = self.root_dir / ".contextly"
        config_path = target_dir / "config.yaml"
        
        if target_dir.is_file():
            raise ContextlyError("Cannot initialize Context-Ly: a file named '.contextly' already exists")
            
        if config_path.exists() and not force:
            return False
            
        try:
            safe_resolve(target_dir, self.root_dir).mkdir(parents=True, exist_ok=True)
            for name in ("memory", "packs"):
                safe_resolve(target_dir / name, self.root_dir).mkdir(exist_ok=True)
            
            detected = self.detect_stack()
            
            config = {
                "project": {
                    "name": self.root_dir.name,
                },
                "depth_limits": {
                    "analyzer": 6,
                    "generator_tree": 4,
                    "scanners": 4,
                    "discovery": 4
                },
                "packer": {
                    "max_file_size_mb": 5
                },
                "stack": {
                    "languages": detected["languages"],
                    "frameworks": detected["frameworks"]
                },
                "profiles": detected["profiles"],
                "rules": [
                    "add your coding standards here",
                    "e.g., typescript-only",
                    "e.g., no-any"
                ],
                "ai": {
                    "preferredModel": "claude"
                }
            }
            

            ignore_path = self.root_dir / ".contextlyignore"
            if not ignore_path.exists():
                with open(ignore_path, "w", encoding="utf-8") as f:
                    f.write("""# Context-Ly Ignore File
# Add directories and file patterns to exclude from context packing.

# Dependencies
node_modules/
venv/
env/
.venv/
__pycache__/

# Build and Dist
dist/
build/
out/
.next/

# IDEs
.idea/
.vscode/

# Media and Binaries
*.png
*.jpg
*.jpeg
*.gif
*.ico
*.pdf
*.zip
*.tar.gz
""")
                
            atomic_write(config_path, yaml.safe_dump(config, sort_keys=False))
            return True
        except OSError as e:
            raise ContextlyError(f"Failed to initialize Contextly: {str(e)}")
