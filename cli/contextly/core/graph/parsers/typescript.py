from pathlib import Path
from typing import List
from .base import (
    BaseASTParser, EntityField, EntityKind, EntityMethod, ExportBinding,
    ExtractedEntity, ImportBinding, ParsedFileDTO, SymbolOccurrence,
)
from .tsconfig import TypeScriptConfigResolver

try:
    from tree_sitter import Language, Parser
    from tree_sitter_languages import get_language, get_parser
    HAS_TREE_SITTER = True
except ImportError:
    HAS_TREE_SITTER = False

class TypeScriptASTParser(BaseASTParser):
    """
    TypeScript/JavaScript parser using Tree-Sitter.
    Extracts exports and resolves import paths accurately without regex.
    """
    
    def __init__(self, extension: str = "ts"):
        self.parser = None
        self.config_resolver = TypeScriptConfigResolver()
        if HAS_TREE_SITTER:
            try:
                lang_name = 'tsx' if extension.lower() in ('tsx', 'jsx') else 'typescript'
                self.language = get_language(lang_name)
                self.parser = get_parser(lang_name)
            except Exception:
                pass

    def parse(self, file_path: str, content: str, root_dir: str) -> ParsedFileDTO:
        if not HAS_TREE_SITTER or not self.parser:
            return ParsedFileDTO(file_path=file_path, exports=[], imports=[], error="Tree-sitter not available")
            
        try:
            source_bytes = content.encode("utf-8")
            if len(source_bytes) > 500 * 1024:
                return ParsedFileDTO(file_path=file_path, exports=[], imports=[], error="File exceeds 500KB AST parse limit")
                
            root = Path(root_dir).resolve()
            source = root / file_path
            config = self.config_resolver.options_for(source, root)
            tree = self.parser.parse(source_bytes)

            def node_text(node) -> str:
                return source_bytes[node.start_byte:node.end_byte].decode("utf-8")

            exports: List[str] = []
            imports: List[str] = []
            entities: List[ExtractedEntity] = []
            import_bindings: List[ImportBinding] = []
            export_bindings: List[ExportBinding] = []
            star_exports: List[str] = []
            import_lines = {}

            def add_import(literal):
                if literal is None or literal.type != "string":
                    return None
                module = self.config_resolver.resolve(node_text(literal)[1:-1], source, root, config)
                imports.append(module)
                import_lines.setdefault(module, literal.start_point[0] + 1)
                return module

            def add_bindings(statement, module):
                clause = next((child for child in statement.named_children if child.type == "import_clause"), None)
                if clause is None or module is None:
                    return
                for child in clause.named_children:
                    if child.type == "identifier":
                        import_bindings.append(ImportBinding(
                            local_name=node_text(child), module=module, imported_name="default",
                            line=child.start_point[0] + 1,
                        ))
                    elif child.type == "namespace_import" and child.named_children:
                        import_bindings.append(ImportBinding(
                            local_name=node_text(child.named_children[-1]), module=module,
                            line=child.start_point[0] + 1,
                        ))
                    elif child.type == "named_imports":
                        for specifier in child.named_children:
                            name = specifier.child_by_field_name("name")
                            if name is not None:
                                alias = specifier.child_by_field_name("alias")
                                import_bindings.append(ImportBinding(
                                    local_name=node_text(alias or name), module=module,
                                    imported_name=node_text(name), line=specifier.start_point[0] + 1,
                                ))

            function_scopes = {
                "function_declaration", "function_expression", "arrow_function", "method_definition",
                "generator_function", "generator_function_declaration",
            }

            def extract_calls(scope) -> List[SymbolOccurrence]:
                calls = []
                local_names = set()
                single_parameter = scope.child_by_field_name("parameter")
                if single_parameter is not None and single_parameter.type == "identifier":
                    local_names.add(node_text(single_parameter))
                stack = [scope]
                while stack:
                    current = stack.pop()
                    if current != scope and current.type in function_scopes:
                        if scope.type == "class_declaration" and current.type == "method_definition":
                            calls.extend(extract_calls(current))
                        elif current.type.endswith("_declaration"):
                            name = current.child_by_field_name("name")
                            if name is not None:
                                local_names.add(node_text(name))
                        continue
                    if current.type in {"required_parameter", "optional_parameter", "variable_declarator"}:
                        name = current.child_by_field_name("pattern") or current.child_by_field_name("name")
                        if name is not None and name.type == "identifier":
                            local_names.add(node_text(name))
                    if current.type == "call_expression":
                        function = current.child_by_field_name("function")
                        if function is not None and function.type in {"identifier", "member_expression"}:
                            calls.append(SymbolOccurrence(
                                name=node_text(function), start_line=function.start_point[0] + 1,
                                end_line=function.end_point[0] + 1,
                            ))
                    stack.extend(reversed(current.named_children))
                for call in calls:
                    call.shadowed = call.shadowed or call.name.split(".")[0] in local_names
                return calls

            def record_entity(entity_node, name, kind, callable_node=None):
                calls = extract_calls(callable_node or entity_node)
                return ExtractedEntity(
                    name=name, kind=kind, calls=calls,
                    called_entities=sorted({call.name for call in calls}),
                    start_line=entity_node.start_point[0] + 1,
                    end_line=entity_node.end_point[0] + 1,
                )

            # Main Iterative AST Traversal
            stack = [tree.root_node]
            while stack:
                node = stack.pop()
                
                # Handle imports
                if node.type == 'import_statement':
                    module = add_import(node.child_by_field_name("source"))
                    if node.parent == tree.root_node:
                        add_bindings(node, module)
                elif node.type == "call_expression":
                    function = node.child_by_field_name("function")
                    arguments = node.child_by_field_name("arguments")
                    if function and arguments and node_text(function) in {"import", "require"}:
                        first = next((child for child in arguments.named_children if child.type != "comment"), None)
                        add_import(first)
                            
                # Handle exports
                elif node.type == 'export_statement':
                    module = add_import(node.child_by_field_name("source"))
                    if module and any(child.type == "*" for child in node.children):
                        star_exports.append(module)
                    is_default = any(child.type == "default" for child in node.children)
                    for child in node.children:
                        if child.type == 'lexical_declaration' or child.type == 'variable_declaration':
                            for decl in child.children:
                                if decl.type == 'variable_declarator':
                                    name_node = decl.child_by_field_name('name')
                                    if name_node:
                                        exports.append(node_text(name_node))
                        elif child.type in ('function_declaration', 'class_declaration', 'interface_declaration', 'type_alias_declaration'):
                            name_node = child.child_by_field_name('name')
                            if name_node:
                                name = node_text(name_node)
                                if is_default:
                                    export_bindings.append(ExportBinding(name="default", symbol=name))
                                else:
                                    exports.append(name)
                        elif child.type == 'export_clause':
                            for spec in child.children:
                                if spec.type == 'export_specifier':
                                    name_node = spec.child_by_field_name('name')
                                    if name_node:
                                        symbol = node_text(name_node)
                                        alias = spec.child_by_field_name("alias")
                                        exported = node_text(alias) if alias is not None else symbol
                                        exports.append(exported)
                                        export_bindings.append(ExportBinding(
                                            name=exported, symbol=symbol, module=module,
                                        ))
                        elif child.type == "identifier" and is_default:
                            export_bindings.append(ExportBinding(name="default", symbol=node_text(child)))
                            exports.append("default")
                        elif child.type == 'default' or child.type == 'identifier':
                            exports.append('default')
                
                # Extract Entities
                if node.type in ('class_declaration', 'interface_declaration', 'type_alias_declaration'):
                    name_node = node.child_by_field_name('name')
                    if name_node:
                        name = node_text(name_node)
                        kind = EntityKind.CLASS if node.type == 'class_declaration' else EntityKind.INTERFACE
                        
                        parent_classes = []
                        for child in node.children:
                            if child.type in ('class_heritage', 'heritage_clause', 'extends_clause', 'implements_clause'):
                                type_stack = [child]
                                while type_stack:
                                    curr = type_stack.pop()
                                    for hc in reversed(curr.children):
                                        if hc.type in ('identifier', 'type_identifier'):
                                            parent_classes.append(node_text(hc))
                                        else:
                                            type_stack.append(hc)
                                            
                        entity = record_entity(node, name, kind)
                        entity.parent_classes = sorted(set(parent_classes))

                        body_node = node.child_by_field_name('body') or next((c for c in node.children if c.type == 'object_type'), None)
                        if body_node:
                            for member in body_node.children:
                                if member.type in ('public_field_definition', 'property_signature'):
                                    prop_name = member.child_by_field_name('name')
                                    if prop_name:
                                        entity.fields.append(EntityField(name=node_text(prop_name)))
                                elif member.type in ('method_definition', 'method_signature'):
                                    meth_name = member.child_by_field_name('name')
                                    if meth_name:
                                        ret_type_node = member.child_by_field_name('return_type')
                                        ret_type = node_text(ret_type_node) if ret_type_node else None
                                        method = EntityMethod(
                                            name=node_text(meth_name),
                                            returns=ret_type
                                        )
                                        params = member.child_by_field_name('parameters')
                                        if params:
                                            for p in params.children:
                                                if p.type in ('required_parameter', 'optional_parameter'):
                                                    pname = p.child_by_field_name('pattern')
                                                    if pname:
                                                        method.inputs.append(EntityField(name=node_text(pname)))
                                        entity.methods.append(method)
                        entities.append(entity)
                        
                elif node.type == 'function_declaration':
                    name_node = node.child_by_field_name('name')
                    if name_node:
                        name = node_text(name_node)
                        ret_type_node = node.child_by_field_name('return_type')
                        ret_type = node_text(ret_type_node) if ret_type_node else None
                        
                        entity = record_entity(node, name, EntityKind.FUNCTION)
                        entity.outputs = ret_type
                        params = node.child_by_field_name('parameters')
                        if params:
                            for p in params.children:
                                if p.type in ('required_parameter', 'optional_parameter'):
                                    pname = p.child_by_field_name('pattern')
                                    if pname:
                                        entity.inputs.append(EntityField(name=node_text(pname)))
                        entities.append(entity)
                
                elif node.type == "variable_declarator":
                    declaration = node.parent
                    container = declaration.parent if declaration is not None else None
                    if container is not None and container.type in {"program", "export_statement"}:
                        name = node.child_by_field_name("name")
                        value = node.child_by_field_name("value")
                        if name is not None and value is not None and value.type in function_scopes:
                            entities.append(record_entity(declaration, node_text(name), EntityKind.FUNCTION, value))

                # Push children to stack (reversed to maintain DFS order)
                stack.extend(reversed(node.children))
            
            return ParsedFileDTO(
                file_path=file_path,
                exports=sorted(set(exports)),
                imports=sorted(set(imports)),
                entities=entities,
                import_bindings=import_bindings,
                export_bindings=export_bindings,
                star_exports=star_exports,
                import_lines=import_lines,
                binding_metadata=True,
            )
            
        except Exception as e:
            return ParsedFileDTO(file_path=file_path, exports=[], imports=[], error=f"TS ParseError: {str(e)}")
