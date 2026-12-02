from collections import defaultdict

from ...types.models import KnowledgeGraph, NodeType, RelationshipType


def summarize_imports(graph: KnowledgeGraph):
    """Find likely entry points and rank files by unique importing files."""
    files = {node.id: node for node in graph.nodes if node.type == NodeType.FILE}
    incoming = defaultdict(set)
    outgoing = set()
    for edge in graph.relationships:
        if (
            edge.type == RelationshipType.IMPORTS
            and edge.source_id in files
            and edge.target_id in files
            and edge.source_id != edge.target_id
        ):
            incoming[edge.target_id].add(edge.source_id)
            outgoing.add(edge.source_id)

    likely_entry_names = {"__main__", "app", "asgi", "cli", "index", "main", "manage", "server", "wsgi"}
    entries = [
        node for node in files.values()
        if (
            (node.id in outgoing and not incoming[node.id])
            or (node.name.casefold() in likely_entry_names and len(incoming[node.id]) < 3)
        )
    ]
    hubs = [(files[node_id], len(sources)) for node_id, sources in incoming.items() if sources]
    entries.sort(key=lambda node: (node.name.casefold() not in likely_entry_names, node.path))
    hubs.sort(key=lambda item: (-item[1], item[0].path))
    return entries, hubs
