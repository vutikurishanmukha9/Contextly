from typing import Dict, Iterable, List, Optional, Set
import hashlib
from pathlib import Path

from .parsers.base import EntityKind, ImportBinding, ParsedFileDTO
from ...types.models import (
    KnowledgeGraph, 
    KnowledgeNode, 
    NodeType, 
    Relationship, 
    RelationshipType,
    SourceLocation,
)

class GraphAssembler:
    """
    Knowledge Graph Assembler.
    Two-pass assembler using Fast LSP pattern with FQN-based symbol resolution.
    Pass 1: Node Registration (Files & Entities)
    Pass 2: Relationship Resolution (Imports, Calls, Extends, Implements, Returns)
    """
    
    def __init__(self):
        self.graph = KnowledgeGraph(nodes=[], relationships=[])
        # Mapping from module absolute repository paths to file node_id
        self._path_to_node_id: Dict[str, str] = {}
        self._path_to_priority: Dict[str, int] = {}
        self._exact_to_node_id: Dict[str, str] = {}
        
        # Symbol Tables for Entities
        self._fqn_to_node_id: Dict[str, str] = {}
        # Simple name to list of FQNs (for fuzzy matching when exact isn't possible)
        self._name_to_fqns: Dict[str, List[str]] = {}
        # Suffix matching cache to avoid O(N) ends-with searches
        self._suffix_to_fqn: Dict[str, Set[str]] = {}
        
        # Track unresolved nodes we create to avoid duplicates
        self._unresolved_nodes: Dict[str, str] = {}
        self._file_paths: Dict[str, str] = {}
        self._symbols: Dict[str, Dict[str, str]] = {}
        self._bindings: Dict[str, Dict[str, ImportBinding]] = {}
        self._exports = {}
        self._star_exports: Dict[str, List[str]] = {}
        self._declared_exports: Dict[str, Set[str]] = {}

    def _get_module_path(self, file_path: str) -> str:
        """Convert a file path to a module path (e.g. src/utils.py -> src.utils)"""
        p = Path(file_path)
        # Strip extension
        module_path = p.with_suffix('').as_posix()
        return module_path.replace('/', '.')

    def add_node(self, dto: ParsedFileDTO) -> str:
        """
        Pass 1: Registers a file and all its extracted entities into the graph.
        Returns the stable node ID of the file.
        """
        # 1. Create File Node
        if dto.file_path in self._exact_to_node_id:
            return self._exact_to_node_id[dto.file_path]
            
        file_hash = hashlib.sha256(dto.file_path.encode("utf-8")).hexdigest()[:12]
        file_node_id = f"file_{file_hash}"
        
        file_node = KnowledgeNode(
            id=file_node_id,
            type=NodeType.FILE,
            name=Path(dto.file_path).stem,
            path=dto.file_path,
            metadata={
                **({"exports": dto.exports} if dto.exports else {}),
                **({"content_hash": dto.content_hash} if dto.content_hash else {}),
            },
        )
        self.graph.nodes.append(file_node)
        
        # 2. Register File in resolution tables
        base_path = dto.file_path
        ext = ""
        if "." in dto.file_path:
            base_path = dto.file_path.rsplit(".", 1)[0]
            ext = dto.file_path.rsplit(".", 1)[1].lower()
            
        EXT_PRIORITY = {
            "ts": 100, "tsx": 90, "py": 80, "js": 70, "jsx": 60,
            "css": 10, "scss": 10, "test": 0, "spec": 0, "md": 0,
            "json": 0, "yaml": 0, "yml": 0
        }
        priority = EXT_PRIORITY.get(ext, 50)
        
        current_priority = self._path_to_priority.get(base_path, -1)
        if priority > current_priority:
            self._path_to_node_id[base_path] = file_node_id
            self._path_to_priority[base_path] = priority
            
        self._exact_to_node_id[dto.file_path] = file_node_id
        self._file_paths[file_node_id] = dto.file_path
        self._symbols[dto.file_path] = {}
        imports_by_name = {}
        for binding in dto.import_bindings:
            imports_by_name.setdefault(binding.local_name, []).append(binding)
        # Repeated bindings can depend on runtime execution order.
        self._bindings[dto.file_path] = {
            name: bindings[0] for name, bindings in imports_by_name.items() if len(bindings) == 1
        }
        self._exports[dto.file_path] = {binding.name: binding for binding in dto.export_bindings}
        self._declared_exports[dto.file_path] = set(dto.exports)
        self._star_exports[dto.file_path] = dto.star_exports
        
        # 3. Create Entity Nodes
        module_path = self._get_module_path(dto.file_path)
        for entity in dto.entities:
            fqn = f"{module_path}.{entity.name}"
            if entity.name in self._symbols[dto.file_path]:
                continue

            entity_key = f"{dto.file_path}::{entity.name}"
            entity_hash = hashlib.sha256(entity_key.encode("utf-8")).hexdigest()[:12]
            entity_node_id = f"entity_{entity_hash}"
            
            # Map EntityKind to NodeType
            kind_map = {
                EntityKind.CLASS: NodeType.CLASS,
                EntityKind.FUNCTION: NodeType.FUNCTION,
                EntityKind.INTERFACE: NodeType.INTERFACE,
                EntityKind.SCHEMA: NodeType.SCHEMA,
                EntityKind.ENUM: NodeType.ENUM,
            }
            node_type = kind_map.get(entity.kind, NodeType.UNKNOWN)
            
            entity_node = KnowledgeNode(
                id=entity_node_id,
                type=node_type,
                name=entity.name,
                path=dto.file_path,
                metadata={
                    "fqn": fqn, "purpose": entity.purpose,
                    "start_line": entity.start_line, "end_line": entity.end_line,
                }
            )
            self.graph.nodes.append(entity_node)
            
            # Add CONTAINS relationship
            self.graph.relationships.append(Relationship(
                source_id=file_node_id,
                target_id=entity_node_id,
                type=RelationshipType.CONTAINS,
                confidence=1.0,
                resolution_method="ast_containment",
                location=self._location(dto.file_path, entity.start_line, entity.end_line)
            ))
            
            # Add to entity symbol tables
            self._symbols[dto.file_path][entity.name] = entity_node_id
            self._fqn_to_node_id.setdefault(fqn, entity_node_id)
            if entity.name not in self._name_to_fqns:
                self._name_to_fqns[entity.name] = []
            self._name_to_fqns[entity.name].append(fqn)
            
            # Cache all dotted suffixes for fast resolution
            parts = fqn.split('.')
            if len(parts) > 1:
                for i in range(1, len(parts)):
                    suffix = '.'.join(parts[i:])
                    self._suffix_to_fqn.setdefault(suffix, set()).add(fqn)
            
        return file_node_id

    def build_relationships(self, dtos: Iterable[ParsedFileDTO]):
        """
        Pass 2: Establishes relationships (Imports, Calls, Extends, Implements, Returns).
        """
        for dto in dtos:
            file_node_id = self._exact_to_node_id.get(dto.file_path)
            if not file_node_id:
                continue
                
            # File-level IMPORTS
            imported_file_ids = set()
            for imp in dto.imports:
                target_id = self._resolve_file_target_id(imp, dto.file_path)
                if target_id and target_id not in imported_file_ids and target_id != file_node_id:
                    self.graph.relationships.append(Relationship(
                        source_id=file_node_id,
                        target_id=target_id,
                        type=RelationshipType.IMPORTS,
                        confidence=1.0,
                        resolution_method="static_import",
                        location=self._location(dto.file_path, dto.import_lines.get(imp))
                    ))
                    imported_file_ids.add(target_id)
            
            for entity in dto.entities:
                entity_node_id = self._symbols[dto.file_path].get(entity.name)
                if entity_node_id is None:
                    continue
                if dto.binding_metadata:
                    for call in entity.calls:
                        location = self._location(dto.file_path, call.start_line, call.end_line)
                        self._add_symbol_edge(
                            entity_node_id, call.name, dto.file_path, RelationshipType.CALLS,
                            location, shadowed=call.shadowed,
                        )
                    references = [(name, RelationshipType.EXTENDS) for name in entity.parent_classes]
                    references.extend(
                        (name, RelationshipType.RETURNS)
                        for name in (entity.outputs, *(method.returns for method in entity.methods))
                        if name
                    )
                    for name, relation in references:
                        self._add_symbol_edge(
                            entity_node_id, name, dto.file_path, relation,
                            self._location(dto.file_path, entity.start_line, entity.end_line),
                        )
                else:
                    module_path = self._get_module_path(dto.file_path)
                    references = [(name, RelationshipType.CALLS) for name in entity.called_entities]
                    references.extend((name, RelationshipType.EXTENDS) for name in entity.parent_classes)
                    references.extend(
                        (name, RelationshipType.RETURNS)
                        for name in (entity.outputs, *(method.returns for method in entity.methods))
                        if name
                    )
                    for name, relation in references:
                        self._resolve_and_add_relationship(entity_node_id, name, module_path, relation)

    @staticmethod
    def _location(path: str, start: Optional[int], end: Optional[int] = None) -> Optional[SourceLocation]:
        if start is None:
            return None
        return SourceLocation(path=path, start_line=start, end_line=end or start)

    def _module_path(self, module: str, importer: str) -> Optional[str]:
        file_id = self._resolve_file_target_id(module, importer)
        return self._file_paths.get(file_id) if file_id else None

    def _exported(
        self, path: str, name: str, seen: frozenset[tuple[str, str]] = frozenset(),
    ) -> Optional[str]:
        key = (path, name)
        if key in seen or len(seen) >= 32:
            return None
        seen = seen | {key}
        exported = self._exports[path].get(name)
        if exported is not None:
            if exported.module is not None:
                target_path = self._module_path(exported.module, path)
                return self._exported(target_path, exported.symbol, seen) if target_path else None
            target = self._symbols[path].get(exported.symbol)
            if target:
                return target
            binding = self._bindings[path].get(exported.symbol)
            return self._bound_symbol(path, binding, [], seen) if binding else None

        is_python = Path(path).suffix.lower() in {".py", ".pyw"}
        target = self._symbols[path].get(name) if is_python or name in self._declared_exports[path] else None
        if target:
            return target
        if is_python:
            binding = self._bindings[path].get(name)
            if binding:
                return self._bound_symbol(path, binding, [], seen)
        if name == "default":
            return None
        candidates = set()
        for module in self._star_exports[path]:
            target_path = self._module_path(module, path)
            if target_path:
                target = self._exported(target_path, name, seen)
                if target:
                    candidates.add(target)
        return next(iter(candidates)) if len(candidates) == 1 else None

    def _bound_symbol(
        self, path: str, binding: ImportBinding, attributes: List[str],
        seen: frozenset[tuple[str, str]] = frozenset(),
    ) -> Optional[str]:
        module = binding.module
        if binding.imported_name is not None and not attributes:
            target_path = self._module_path(module, path)
            return self._exported(target_path, binding.imported_name, seen) if target_path else None
        if binding.imported_name is None and len(attributes) == 1:
            target_path = self._module_path(module, path)
            return self._exported(target_path, attributes[0], seen) if target_path else None
        if Path(path).suffix in {".py", ".pyw"} and attributes:
            parts = [binding.imported_name] if binding.imported_name else []
            parts.extend(attributes[:-1])
            separator = "/" if "/" in module or module == "." else "."
            submodule = separator.join([module, *parts])
            target_path = self._module_path(submodule, path)
            if target_path:
                return self._exported(target_path, attributes[-1], seen)
        return None

    def _add_symbol_edge(
        self, source: str, name: str, path: str, relation: RelationshipType,
        location: Optional[SourceLocation], *, shadowed: bool = False,
    ) -> None:
        target = None
        method = "unresolved_external"
        local_name, *attributes = name.split(".")
        if shadowed:
            method = "unresolved_shadowed"
        else:
            binding = self._bindings[path].get(local_name)
            if binding:
                target = self._bound_symbol(path, binding, attributes)
                method = "imported_symbol" if target else "unresolved_import"
            elif not attributes:
                target = self._symbols[path].get(name)
                if target:
                    method = "file_local_match"
        self.graph.relationships.append(Relationship(
            source_id=source, target_id=target or self._get_or_create_unresolved(name),
            type=relation, confidence=1.0 if target else 0.0, resolution_method=method,
            location=location,
        ))

    def _resolve_and_add_relationship(self, source_id: str, target_name: str, current_module: str, rel_type: RelationshipType):
        """Resolves a symbol name to an Entity Node ID or creates an UNRESOLVED_EXTERNAL."""
        # 1. Exact local match
        local_fqn = f"{current_module}.{target_name}"
        if local_fqn in self._fqn_to_node_id:
            self.graph.relationships.append(Relationship(
                source_id=source_id,
                target_id=self._fqn_to_node_id[local_fqn],
                type=rel_type,
                confidence=1.0,
                resolution_method="file_local_match"
            ))
            return
            
        # 2. Heuristic/Fuzzy match globally
        # (A real LSP would track exactly which import gave us this name. We do a global fuzzy lookup.)
        if target_name in self._name_to_fqns:
            candidates = self._name_to_fqns[target_name]
            if len(candidates) == 1:
                self.graph.relationships.append(Relationship(
                    source_id=source_id,
                    target_id=self._fqn_to_node_id[candidates[0]],
                    type=rel_type,
                    confidence=0.8,
                    resolution_method="fuzzy_global_exact_name"
                ))
                return
            # An unqualified symbol with multiple definitions is ambiguous. Linking it
            # to an arbitrary insertion-order candidate produces false dependency and
            # impact results, so keep it unresolved until import-aware resolution exists.
                
        # 3. Handle dot-separated attributes (e.g. sqlalchemy.create_engine)
        if "." in target_name:
            candidates = self._suffix_to_fqn.get(target_name, set())
            if len(candidates) == 1:
                self.graph.relationships.append(Relationship(
                    source_id=source_id,
                    target_id=self._fqn_to_node_id[next(iter(candidates))],
                    type=rel_type,
                    confidence=0.6,
                    resolution_method="fuzzy_suffix_match"
                ))
                return

        # 4. Unresolved Fallback
        unresolved_id = self._get_or_create_unresolved(target_name)
        self.graph.relationships.append(Relationship(
            source_id=source_id,
            target_id=unresolved_id,
            type=rel_type,
            confidence=1.0,
            resolution_method="unresolved_external"
        ))

    def _get_or_create_unresolved(self, name: str) -> str:
        if name in self._unresolved_nodes:
            return self._unresolved_nodes[name]
            
        ext_hash = hashlib.sha256(name.encode("utf-8")).hexdigest()[:12]
        ext_id = f"ext_{ext_hash}"
        
        self.graph.nodes.append(KnowledgeNode(
            id=ext_id,
            type=NodeType.UNRESOLVED_EXTERNAL,
            name=name,
            path="external",
            metadata={"fqn": name}
        ))
        self._unresolved_nodes[name] = ext_id
        return ext_id

    def _resolve_file_target_id(self, import_path: str, source_path: str = "") -> Optional[str]:
        if not import_path:
            return None
        explicit_relative = import_path.startswith("./")
        import_path = import_path.removeprefix("./")
        if import_path == "." and Path(source_path).suffix in {".py", ".pyw"}:
            return self._exact_to_node_id.get("__init__.py")
        if import_path in self._exact_to_node_id:
            return self._exact_to_node_id[import_path]

        if Path(source_path).suffix.lower() in {".py", ".pyw"}:
            module = Path(import_path.replace(".", "/")) if "/" not in import_path else Path(import_path)
            roots = [Path(".")]
            if "/" not in import_path and not explicit_relative:
                roots.extend([Path("src"), *Path(source_path).parents])
            for directory in roots:
                base = directory / module
                candidates = [base.with_suffix(".py"), base.with_suffix(".pyw"), base / "__init__.py"]
                for candidate in candidates:
                    node_id = self._exact_to_node_id.get(candidate.as_posix())
                    if node_id:
                        return node_id
            return None

        path = Path(import_path)
        replacements = {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}
        for suffix in replacements.get(path.suffix, ()):
            alternate = self._exact_to_node_id.get(path.with_suffix(suffix).as_posix())
            if alternate:
                return alternate

        if import_path in self._path_to_node_id:
            return self._path_to_node_id[import_path]
        
        index_path = f"{import_path}/index"
        if index_path in self._path_to_node_id:
            return self._path_to_node_id[index_path]
            
        index_path2 = f"{import_path}/__init__"
        if index_path2 in self._path_to_node_id:
            return self._path_to_node_id[index_path2]
            
        return None
