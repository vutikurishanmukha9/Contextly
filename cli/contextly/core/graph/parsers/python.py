import ast
from pathlib import Path
from typing import List, Optional
from .base import (
    BaseASTParser, EntityField, EntityKind, EntityMethod, ExtractedEntity,
    ImportBinding, ParsedFileDTO, SymbolOccurrence,
)

def _get_type_name(node: Optional[ast.AST]) -> Optional[str]:
    if node is None:
        return None
    if isinstance(node, ast.Name):
        return node.id
    if hasattr(ast, 'unparse'):
        try:
            return ast.unparse(node)
        except Exception:
            return None
    return None

def _calls_in_scope(node: ast.AST) -> List[SymbolOccurrence]:
    calls = []
    local_names = set()
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        args = node.args
        local_names.update(arg.arg for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs))
        local_names.update(arg.arg for arg in (args.vararg, args.kwarg) if arg is not None)

    stack = list(reversed(node.body))
    while stack:
        child = stack.pop()
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            if isinstance(node, ast.ClassDef) and isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                calls.extend(_calls_in_scope(child))
            elif hasattr(child, "name"):
                local_names.add(child.name)
            continue
        if isinstance(child, (ast.Import, ast.ImportFrom)):
            local_names.update(alias.asname or alias.name.split(".")[0] for alias in child.names)
        if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
            local_names.add(child.id)
        if isinstance(child, ast.Call) and isinstance(child.func, (ast.Name, ast.Attribute)):
            name = _get_type_name(child.func)
            if name:
                calls.append(SymbolOccurrence(
                    name=name, start_line=child.lineno,
                    end_line=child.end_lineno or child.lineno,
                ))
        stack.extend(reversed(list(ast.iter_child_nodes(child))))

    for call in calls:
        call.shadowed = call.shadowed or call.name.split(".")[0] in local_names
    return calls


class PythonASTParser(BaseASTParser):
    """
    Python parser using the native AST module.
    Safely resolves relative imports to their absolute paths within the repository.
    """
    
    def parse(self, file_path: str, content: str, root_dir: str) -> ParsedFileDTO:
        try:
            # Prevent zip-bomb/DoS attacks by limiting AST parseable file size
            if len(content) > 500 * 1024:
                return ParsedFileDTO(file_path=file_path, exports=[], imports=[], error="File exceeds 500KB AST parse limit")
                
            tree = ast.parse(content, filename=file_path)
            
            exports: List[str] = []
            imports: List[str] = []
            
            # Helper to resolve relative imports to absolute repo paths
            root = Path(root_dir).resolve()
            file_dir = (root / file_path).parent
            module_level = set(tree.body)
            bindings = []
            import_lines = {}
            
            explicit_all = None
            entities: List[ExtractedEntity] = []
            
            for node in ast.iter_child_nodes(tree):
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name) and target.id == "__all__":
                            if isinstance(node.value, (ast.List, ast.Tuple)):
                                explicit_all = []
                                for elt in node.value.elts:
                                    if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                        explicit_all.append(elt.value)
                                    elif hasattr(ast, 'Str') and isinstance(elt, getattr(ast, 'Str')):
                                        explicit_all.append(elt.s)
                                        
                # Extract Exports (Classes and Top-Level Functions)
                if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    if not node.name.startswith("_"):
                        exports.append(node.name)
                elif isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name) and not target.id.startswith("_"):
                            exports.append(target.id)
                elif isinstance(node, ast.AnnAssign):
                    if isinstance(node.target, ast.Name) and not node.target.id.startswith("_"):
                        exports.append(node.target.id)
                        
                # Extract Entities (Knowledge Graph V2)
                if isinstance(node, ast.ClassDef):
                    entity = ExtractedEntity(
                        name=node.name,
                        kind=EntityKind.CLASS,
                        purpose=ast.get_docstring(node),
                        start_line=min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)]),
                        end_line=node.end_lineno,
                        calls=_calls_in_scope(node)
                    )
                    for base in node.bases:
                        if isinstance(base, ast.Name):
                            entity.parent_classes.append(base.id)
                        elif hasattr(ast, 'unparse'):
                            try:
                                entity.parent_classes.append(ast.unparse(base))
                            except Exception:
                                pass
                                
                    for dec in node.decorator_list:
                        if isinstance(dec, ast.Name):
                            entity.decorators.append(dec.id)
                        elif isinstance(dec, ast.Call) and isinstance(dec.func, ast.Name):
                            entity.decorators.append(dec.func.id)
                            
                    for child in node.body:
                        if isinstance(child, ast.AnnAssign):
                            if isinstance(child.target, ast.Name):
                                entity.fields.append(EntityField(
                                    name=child.target.id,
                                    type=_get_type_name(child.annotation)
                                ))
                        elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            inputs = []
                            for arg in child.args.args:
                                inputs.append(EntityField(
                                    name=arg.arg,
                                    type=_get_type_name(arg.annotation)
                                ))
                            method_decs = []
                            for dec in child.decorator_list:
                                if isinstance(dec, ast.Name):
                                    method_decs.append(dec.id)
                                elif isinstance(dec, ast.Call) and isinstance(dec.func, ast.Name):
                                    method_decs.append(dec.func.id)
                            
                            method = EntityMethod(
                                name=child.name,
                                inputs=inputs,
                                returns=_get_type_name(child.returns),
                                decorators=method_decs,
                                docstring=ast.get_docstring(child)
                            )
                            entity.methods.append(method)
                    entity.called_entities = sorted({call.name for call in entity.calls})
                    entities.append(entity)
                    
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    inputs = []
                    for arg in node.args.args:
                        inputs.append(EntityField(
                            name=arg.arg,
                            type=_get_type_name(arg.annotation)
                        ))
                    func_decs = []
                    for dec in node.decorator_list:
                        if isinstance(dec, ast.Name):
                            func_decs.append(dec.id)
                        elif isinstance(dec, ast.Call) and isinstance(dec.func, ast.Name):
                            func_decs.append(dec.func.id)
                            
                    entity = ExtractedEntity(
                        name=node.name,
                        kind=EntityKind.FUNCTION,
                        purpose=ast.get_docstring(node),
                        inputs=inputs,
                        outputs=_get_type_name(node.returns),
                        decorators=func_decs,
                        start_line=min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)]),
                        end_line=node.end_lineno,
                        calls=_calls_in_scope(node)
                    )
                    entity.called_entities = sorted({call.name for call in entity.calls})
                    entities.append(entity)
                        
            if explicit_all is not None:
                exports = explicit_all

            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports.append(alias.name)
                        import_lines.setdefault(alias.name, node.lineno)
                        if node in module_level:
                            local = alias.asname or alias.name.split(".")[0]
                            module = alias.name if alias.asname else local
                            bindings.append(ImportBinding(local_name=local, module=module, line=node.lineno))
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    if node.level:
                        directory = file_dir
                        for _ in range(node.level - 1):
                            directory = directory.parent
                        if directory.is_relative_to(root):
                            module = (directory / module.replace(".", "/")).relative_to(root).as_posix()
                            if "/" not in module and module != ".":
                                module = "./" + module
                    for alias in node.names:
                        if not node.module and module:
                            target = (Path(module) / alias.name).as_posix()
                            imports.append(target)
                            import_lines.setdefault(target, node.lineno)
                        else:
                            imports.append(module.removeprefix("./"))
                            import_lines.setdefault(module.removeprefix("./"), node.lineno)
                        if node in module_level and alias.name != "*":
                            bindings.append(ImportBinding(
                                local_name=alias.asname or alias.name, module=module or ".",
                                imported_name=alias.name, line=node.lineno,
                            ))

            # Deduplicate
            return ParsedFileDTO(
                file_path=file_path,
                exports=list(dict.fromkeys(exports)),
                imports=sorted(set(imports)),
                entities=entities,
                import_bindings=bindings,
                import_lines=import_lines,
                binding_metadata=True,
            )
            
        except SyntaxError as e:
            return ParsedFileDTO(file_path=file_path, exports=[], imports=[], error=f"SyntaxError: {str(e)}")
        except Exception as e:
            return ParsedFileDTO(file_path=file_path, exports=[], imports=[], error=f"ParseError: {str(e)}")
