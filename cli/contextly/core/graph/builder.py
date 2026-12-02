import hashlib
import os
import sqlite3
from pathlib import Path
from typing import List, Optional
import concurrent.futures
from contextlib import nullcontext

from ...types.models import KnowledgeGraph
from ...utils.walker import RepoWalker
from .assembler import GraphAssembler
from .index import ParseIndex
from .parsers.base import ParsedFileDTO
from .parsers.registry import ParserRegistry
from ...utils.console import error_console
from ...utils.exceptions import ValidationError
from ...utils.ignore import IgnoreEngine
from ...utils.paths import resolve_source_file, safe_resolve

_WORKER_PARSE_TIMEOUT_SECONDS = 120

def _parse_file(file_path: str, root_dir: str, max_file_size_mb: float = 2.0) -> Optional[ParsedFileDTO]:
    """
    Module-level function required for ProcessPoolExecutor serialization.
    Instantiates the correct parser based on file extension and processes the file.
    Uses thread-local storage to guarantee thread safety inside thread pools.
    """
    try:
        root_path = Path(root_dir)
        file_path_obj = Path(file_path)

        # Guard: enforce a hard ceiling to prevent OOM on generated bundles
        _AST_PARSE_MAX_BYTES = int(max_file_size_mb * 1024 * 1024)

        try:
            abs_path = resolve_source_file(root_path / file_path_obj, root_path)
            with open(abs_path, "rb") as f:
                file_size = os.fstat(f.fileno()).st_size
                if file_size > _AST_PARSE_MAX_BYTES:
                    return ParsedFileDTO(file_path=file_path, exports=[], imports=[], error=f"Skipped: file size {file_size} exceeds {_AST_PARSE_MAX_BYTES} byte AST parse limit")
                raw_bytes = f.read(_AST_PARSE_MAX_BYTES + 1)
                if len(raw_bytes) > _AST_PARSE_MAX_BYTES:
                    return ParsedFileDTO(file_path=file_path, error="Skipped: file grew beyond AST parse limit")
        except (OSError, ValidationError):
            return None

        if b'\x00' in raw_bytes[:1024]:
            is_valid_utf16 = False
            first_kb = raw_bytes[:1024]
            import codecs
            has_bom = first_kb.startswith(codecs.BOM_UTF16_LE) or first_kb.startswith(codecs.BOM_UTF16_BE)
            even_kb = first_kb if len(first_kb) % 2 == 0 else first_kb[:-1]
            for encoding in ('utf-16', 'utf-16-le', 'utf-16-be'):
                try:
                    text = even_kb.decode(encoding, errors='strict')
                    if text:
                        if has_bom:
                            is_valid_utf16 = True
                            break
                        ascii_chars = sum(1 for c in text if ord(c) < 128 and (c.isprintable() or c.isspace()))
                        if (ascii_chars / len(text)) > 0.3:
                            is_valid_utf16 = True
                            break
                except Exception:
                    continue
                    
            if not is_valid_utf16:
                return None # Silently skip binaries

        try:
            content = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            try:
                from charset_normalizer import from_bytes
                detection = from_bytes(raw_bytes).best()
                if detection is None or detection.encoding is None:
                    return ParsedFileDTO(file_path=file_path, exports=[], imports=[], error="Skipped: undetectable encoding (likely binary)")
                # charset-normalizer provides a coherence score (0.0-1.0); reject low-confidence detections
                _MIN_ENCODING_COHERENCE = 0.5
                if detection.coherence < _MIN_ENCODING_COHERENCE:
                    return ParsedFileDTO(file_path=file_path, exports=[], imports=[], error=f"Skipped: low encoding confidence ({detection.encoding}, coherence={detection.coherence:.2f})")
                content = str(detection)
            except ImportError:
                # charset-normalizer is required for non-UTF-8 files; skip to prevent data corruption from lossy decoding
                return ParsedFileDTO(file_path=file_path, exports=[], imports=[],
                    error="Skipped: non-UTF-8 encoding and charset-normalizer not installed")
            except Exception as e:
                return ParsedFileDTO(file_path=file_path, exports=[], imports=[], error=f"DecodeError: {str(e)}")
            
        ext = file_path_obj.suffix.lower().lstrip(".")
        
        parser = ParserRegistry.get_parser(ext)
        if parser:
            dto = parser.parse(file_path, content, root_dir)
            dto.content_hash = hashlib.sha256(raw_bytes).hexdigest()
            return dto
            
        return None
    except Exception as e:
        return ParsedFileDTO(file_path=file_path, exports=[], imports=[], error=f"ParseError: {str(e)}")

class ImportGraphBuilder:
    """
    Graph Builder orchestrator.
    Handles file discovery, thread/process pool management, and graph assembly delegation.
    """
    
    def __init__(
        self,
        root_dir: Path,
        max_file_size_mb: float = 2.0,
        *,
        target_dir: Optional[Path] = None,
        no_default_excludes: bool = False,
        use_cache: bool = False,
    ):
        self.root_dir = root_dir
        self.target_dir = target_dir or root_dir
        self.no_default_excludes = no_default_excludes
        self.use_cache = use_cache
        self.cache_hits = 0
        self.parse_count = 0
        self.failed_files = {} # file_path -> error_message
        self.max_file_size_mb = max_file_size_mb
        

        # Dynamically load supported extensions from the registry
        self._SUPPORTED_EXTENSIONS = ParserRegistry.supported_extensions()

    def build(self, file_paths: Optional[List[str]] = None) -> KnowledgeGraph:
        """
        Builds the entire repository AST graph concurrently.
        """
        self.assembler = GraphAssembler()
        self.failed_files.clear()
        self.cache_hits = 0
        self.parse_count = 0
        target_files = []

        if file_paths is not None:
            for p in file_paths:
                path_obj = Path(p)
                ext = path_obj.suffix.lower().lstrip(".")
                if ext in self._SUPPORTED_EXTENSIONS:
                    target_files.append(path_obj.as_posix())
        else:
            target_dir = safe_resolve(self.target_dir, self.root_dir)
            root_dir = self.root_dir.resolve()
            ignorer = IgnoreEngine(root_dir, no_default_excludes=self.no_default_excludes)
            walker = RepoWalker(target_dir, skip_predicate=ignorer.is_ignored)

            # 1. Discover all parseable files
            for dirpath, _, filenames in walker.walk():
                dir_path_obj = Path(dirpath)
                for filename in filenames:
                    file_path_obj = dir_path_obj / filename
                    ext = file_path_obj.suffix.lower().lstrip(".")
                    if ext in self._SUPPORTED_EXTENSIONS:
                        full_rel = file_path_obj.relative_to(root_dir).as_posix()
                        target_files.append(full_rel)

        # 2. Concurrently parse files into DTOs
        # Using ProcessPoolExecutor to bypass Python's GIL bottlenecks for CPU-heavy AST parsing.
        
        # We process target_files dynamically to avoid OOM in large repos and prevent worker stalls
        target_files = sorted(set(target_files))
        if not target_files:
            return self.assembler.graph

        root_str = str(self.root_dir)
        
        import tempfile
        from ..diagnostics import DiagnosticsContext
        diagnostics = DiagnosticsContext()
        
        optimal_workers = min(max(1, (os.cpu_count() or 4) - 1), 8)
        if os.environ.get("CI"):
            optimal_workers = min(optimal_workers, 2)
            
        fd, temp_path = tempfile.mkstemp(suffix=".contextly.ast")
        os.close(fd)
        index = None
        try:
            if self.use_cache and (self.root_dir / ".contextly" / "config.yaml").is_file():
                try:
                    index = ParseIndex(
                        self.root_dir.resolve(), target_files, int(self.max_file_size_mb * 1024 * 1024),
                        no_default_excludes=self.no_default_excludes,
                    )
                except (OSError, sqlite3.Error, ValidationError) as error:
                    diagnostics.add_warning("ImportGraphBuilder", f"Parse index unavailable: {error}")

            with open(temp_path, "w", encoding="utf-8") as dto_store:
                keys = {}
                misses = []

                def write_dto(dto, key=""):
                    if dto is None:
                        return
                    if dto.error:
                        self.failed_files[dto.file_path] = dto.error
                        return
                    self.assembler.add_node(dto)
                    dto_store.write(dto.model_dump_json() + "\n")
                    if index is not None and key:
                        index.remember(dto, key)

                for path in target_files:
                    dto, key = index.read(path) if index is not None else (None, "")
                    if dto is None:
                        misses.append(path)
                        keys[path] = key
                    else:
                        self.cache_hits += 1
                        write_dto(dto)
                self.parse_count = len(misses)

                try:
                    import pebble
                    pool_class = pebble.ProcessPool
                except ImportError:
                    pool_class = concurrent.futures.ProcessPoolExecutor
                
                try:
                    if not misses:
                        pool_class = None
                    with pool_class(max_workers=optimal_workers) if pool_class is not None else nullcontext() as executor:
                        future_to_fp = {}
                        file_iterator = iter(misses)
                        
                        # Pre-fill the queue to keep workers busy
                        for _ in range(optimal_workers * 2):
                            try:
                                fp = next(file_iterator)
                                if hasattr(executor, 'schedule'):
                                    fut = executor.schedule(_parse_file, args=(fp, root_str, self.max_file_size_mb), timeout=_WORKER_PARSE_TIMEOUT_SECONDS)
                                else:
                                    fut = executor.submit(_parse_file, fp, root_str, self.max_file_size_mb)
                                future_to_fp[fut] = fp
                            except StopIteration:
                                break
                                
                        while future_to_fp:
                            done, _ = concurrent.futures.wait(
                                future_to_fp.keys(), return_when=concurrent.futures.FIRST_COMPLETED, timeout=120
                            )
                            
                            if not done:
                                diagnostics.add_error("ImportGraphBuilder", "File parsing exceeded global 120s timeout")
                                for fut in future_to_fp:
                                    fut.cancel()
                                break
                                
                            for future in done:
                                fp = future_to_fp.pop(future)
                                try:
                                    write_dto(future.result(), keys[fp])
                                except Exception as e:
                                    self.failed_files[fp] = f"ConcurrencyError: {str(e)}"
                                    
                                # Feed the next file instantly
                                try:
                                    next_fp = next(file_iterator)
                                    if hasattr(executor, 'schedule'):
                                        fut = executor.schedule(_parse_file, args=(next_fp, root_str, self.max_file_size_mb), timeout=_WORKER_PARSE_TIMEOUT_SECONDS)
                                    else:
                                        fut = executor.submit(_parse_file, next_fp, root_str, self.max_file_size_mb)
                                    future_to_fp[fut] = next_fp
                                except StopIteration:
                                    pass
                except Exception as e:
                    diagnostics.add_warning("ImportGraphBuilder", f"ProcessPool fallback to sequential due to: {str(e)}")
                    self.assembler = GraphAssembler()
                    self.failed_files.clear()
                    dto_store.seek(0)
                    dto_store.truncate()
                    for file_path in target_files:
                        try:
                            cached, key = index.read(file_path) if index is not None else (None, "")
                            dto = cached or _parse_file(file_path, root_str, self.max_file_size_mb)
                            write_dto(dto, key if cached is None else "")
                        except Exception as seq_err:
                            self.failed_files[file_path] = f"SequentialError: {str(seq_err)}"

            if self.failed_files:
                error_console.print(
                    f"[yellow]Warning:[/yellow] AST parsing was partial. "
                    f"Failed to parse {len(self.failed_files)} files out of {len(target_files)}. "
                    f"The resulting graph will be incomplete."
                )

            # Pass 2: Re-read DTOs incrementally to build relationships
            def dto_generator():
                with open(temp_path, "r", encoding="utf-8") as f:
                    for line in f:
                        if line.strip():
                            yield ParsedFileDTO.model_validate_json(line)
                            
            self.assembler.build_relationships(dto_generator())
            
        finally:
            if index is not None:
                index.close()
            try:
                os.remove(temp_path)
            except OSError:
                pass
        
        # Pass 3: Validate the Graph
        from .validator import GraphValidator
        validator = GraphValidator()
        self.assembler.graph = validator.validate(self.assembler.graph)
        self.assembler.graph.nodes.sort(key=lambda node: node.id)
        self.assembler.graph.relationships.sort(
            key=lambda edge: (edge.source_id, edge.target_id, edge.type.value)
        )
        
        return self.assembler.graph
