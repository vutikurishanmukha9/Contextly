import hashlib
import os
import re
import time
import uuid
from pathlib import Path

from .paths import safe_resolve


def _extended_windows_path(path: Path) -> Path:
    if os.name != "nt":
        return path
    absolute = os.path.abspath(path)
    if len(absolute) < 216 or absolute.startswith("\\\\?\\"):
        return path
    if absolute.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + absolute[2:])
    return Path("\\\\?\\" + absolute)

def _cleanup_stale_parts(parent_dir: Path) -> None:
    """Removes orphaned .part files older than 24 hours."""
    now = time.time()
    try:
        for p in parent_dir.glob(".tmp-*.part"):
            if p.is_file():
                try:
                    if now - p.stat().st_mtime > 86400: # 24 hours
                        p.unlink()
                except OSError:
                    pass
    except OSError:
        pass

def atomic_write(filepath: Path, content: str, encoding: str = "utf-8", *, newline=None) -> None:
    """
    Writes content to a file atomically to prevent data corruption during crashes or interrupts.
    Creates a temporary file in the same directory and renames it to the target path.
    """
    filepath = _extended_windows_path(Path(filepath))
    parent_dir = filepath.parent
    parent_dir.mkdir(parents=True, exist_ok=True)
    
    _cleanup_stale_parts(parent_dir)

    # Use a temporary file in the exact same directory to ensure they are on the same filesystem
    # This guarantees that os.replace is an atomic operation.
    # Avoid tempfile's unbounded name-retry loop on Windows network/virus-scanned
    # directories. A UUID name plus O_EXCL remains collision-safe and bounded.
    temp_path = None
    fd = None
    for _ in range(10):
        candidate = parent_dir / f".tmp-{uuid.uuid4().hex}.part"
        try:
            fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            temp_path = str(candidate)
            break
        except FileExistsError:
            continue
    if fd is None or temp_path is None:
        raise OSError(f"Could not reserve a temporary file in {parent_dir}")
    try:
        with os.fdopen(fd, 'w', encoding=encoding, newline=newline) as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno()) # Force write to disk
            
        os.replace(temp_path, filepath)
        
        # Fsync the parent directory to ensure the rename is journaled (POSIX only)
        if os.name == 'posix':
            try:
                fd_dir = os.open(str(parent_dir), os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
                try:
                    os.fsync(fd_dir)
                finally:
                    os.close(fd_dir)
            except OSError:
                pass
    except BaseException:
        # Cleanup temp file on failure
        try:
            os.remove(temp_path)
        except OSError:
            pass
        raise

def sanitize_filename(name: str) -> str:
    """Replaces invalid filename characters with underscores and removes trailing dots/spaces."""
    name = re.sub(r'[\\/*?:"<>|\x00-\x1f]', '_', name)
    return name[:100].rstrip('. ')

def save_command_result(command_name: str, args: list[str], content: str, root_dir: Path) -> Path:
    """
    Saves the command output payload or transcript to the centralized exports directory.
    Format: .contextly/exports/contextly <command_name>[ <args>]/contextly <command_name>[ <args>]_result.md
    """
    if not content:
        content = "No output was generated."
        
    cmd_full_name = f"contextly {command_name}"
    if args:
        args_str = " ".join(args)
        if len(args_str) > 50:
            args_str = args_str[:47] + "..."
        cmd_full_name += f" {args_str}"
        
    safe_name = sanitize_filename(cmd_full_name)
        
    export_dir = safe_resolve(root_dir / ".contextly" / "exports", root_dir)
    cmd_dir = export_dir / safe_name
    out_file = cmd_dir / f"{safe_name}_result.md"
    if os.name == "nt" and len(str(out_file)) >= 250:
        digest = hashlib.sha256("\0".join([command_name, *args]).encode()).hexdigest()[:10]
        safe_name = f"contextly {sanitize_filename(command_name)[:24]}-{digest}"
        out_file = export_dir / safe_name / "result.md"
    safe_resolve(out_file.parent, root_dir)
    if os.name == "nt" and len(str(out_file)) >= 250:
        out_file = _extended_windows_path(out_file)
    atomic_write(out_file, content)
    
    return out_file
