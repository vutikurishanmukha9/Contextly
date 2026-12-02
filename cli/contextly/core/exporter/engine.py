from datetime import datetime
from pathlib import Path
import uuid

import pyperclip

from ...utils.console import clipboard_allowed
from ...utils.exceptions import ContextlyError
from ...utils.io import atomic_write
from ...utils.paths import resolve_source_file, safe_resolve
from ...utils.payload import fuse_context


class ExporterEngine:
    def __init__(self, root_dir: Path):
        self.root_dir = root_dir

    def export(self, pack_name: str, copy_to_clipboard: bool = True) -> tuple[Path, bool]:
        """
        Fuses intelligence and context packs.
        Returns a tuple of (export_path, clipboard_success).
        """
        safe_file_pack_name = Path(pack_name).name
        if not safe_file_pack_name or safe_file_pack_name in (".", ".."):
            raise ContextlyError("Invalid pack name provided.")
            
        project_context_path = self.root_dir / "PROJECT_CONTEXT.md"
        packs_dir = self.root_dir / ".contextly" / "packs"
        pack_path = packs_dir / f"{safe_file_pack_name}.contextpack.md"

        if not project_context_path.is_file():
            raise ContextlyError(
                "PROJECT_CONTEXT.md not found in the current directory. "
                "Please run 'contextly analyze' first."
            )
        if not pack_path.is_file():
            raise ContextlyError(
                f"Context Pack '{pack_name}' not found at {pack_path.relative_to(self.root_dir)}. "
                "Please run 'contextly pack <dir>' to generate it."
            )

        try:
            intel_input = resolve_source_file(project_context_path, self.root_dir)
            pack_input = safe_resolve(pack_path, self.root_dir)
            pack_input.relative_to(safe_resolve(packs_dir, self.root_dir))
            with open(intel_input, "r", encoding="utf-8") as intel_file:
                intelligence = intel_file.read()
            with open(pack_input, "r", encoding="utf-8") as pack_file:
                payload = fuse_context(intelligence, pack_file.read(), safe_file_pack_name)
        except (ContextlyError, OSError, ValueError) as error:
            raise ContextlyError(f"Error reading files: {error}") from error

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        unique_id = uuid.uuid4().hex[:8]
        try:
            export_dir = safe_resolve(self.root_dir / ".contextly" / "exports", self.root_dir)
            export_path = export_dir / f"export_{safe_file_pack_name}_{timestamp}_{unique_id}.md"
            atomic_write(export_path, payload)
        except (ContextlyError, OSError, ValueError) as error:
            raise ContextlyError(f"Error writing export file: {error}") from error

        clipboard_success = False
        if clipboard_allowed(not copy_to_clipboard):
            try:
                if export_path.stat().st_size <= 4 * 1024 * 1024:
                    pyperclip.copy(payload)
                    clipboard_success = True
            except Exception:
                pass
        return export_path, clipboard_success
