import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ...types.models import KnowledgeGraph, KnowledgeNode, NodeType, RelationshipType
from .changes import ChangedFile


@dataclass
class Excerpt:
    path: str
    start_line: int
    end_line: Optional[int]
    priority: int
    symbol: Optional[str] = None
    reasons: list[str] = field(default_factory=list)


def task_terms(value: str) -> set[str]:
    split_camel_case = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", value)
    return set(re.findall(r"[^\W_]{2,}", split_camel_case.casefold()))


def is_test_path(path: str) -> bool:
    normalized = Path(path)
    return (
        any(part.casefold() in {"test", "tests", "__tests__", "spec", "specs"} for part in normalized.parts[:-1])
        or normalized.name.startswith("test_")
        or normalized.stem.endswith(("_test", ".test", ".spec"))
    )


def plan_excerpts(graph: KnowledgeGraph, changes: list[ChangedFile], task: str) -> list[Excerpt]:
    nodes = {node.id: node for node in graph.nodes if node.type != NodeType.UNRESOLVED_EXTERNAL}
    files = {node.path: node for node in nodes.values() if node.type == NodeType.FILE}
    by_path = defaultdict(list)
    for node in nodes.values():
        if node.metadata.get("start_line"):
            by_path[node.path].append(node)

    candidates = {}

    def add(path, start, end, priority, reason, symbol=None):
        key = (path, start, end)
        candidate = candidates.get(key)
        if candidate is None:
            candidate = Excerpt(path, start, end, priority, symbol)
            candidates[key] = candidate
        candidate.priority = max(priority, candidate.priority)
        if reason not in candidate.reasons:
            candidate.reasons.append(reason)

    def add_node(node: KnowledgeNode, priority: int, reason: str):
        if node.type == NodeType.FILE:
            symbols = sorted(by_path[node.path], key=lambda child: (child.metadata["start_line"], child.name))
            for child in symbols[:6]:
                add_node(child, priority, reason)
            if not symbols:
                add(node.path, 1, 80, priority, reason)
        else:
            start = node.metadata.get("start_line")
            end = node.metadata.get("end_line")
            if start and end:
                add(node.path, start, end, priority, reason, node.name)

    changed_paths = set()
    changed_symbols = set()
    for change in changes:
        if change.status == "D":
            continue
        changed_paths.add(change.path)
        symbols = by_path[change.path]
        for start, end in change.ranges or [(1, 10**9)]:
            for node in symbols:
                if node.metadata["start_line"] <= end and start <= node.metadata["end_line"]:
                    changed_symbols.add(node.id)
                    add_node(node, 130, f"Definition overlaps a Git change in {change.path}")
        for start, end in change.ranges:
            if any(
                node.metadata["start_line"] <= start and end <= node.metadata["end_line"]
                for node in symbols
            ):
                add(change.path, start, end, 124, "Changed lines")
            else:
                add(change.path, max(1, start - 2), end + 2, 124, "Changed lines with neighboring context")
        if not change.ranges and not symbols:
            add(change.path, 1, 80, 124, "New or renamed file")

    relevant_edges = {
        RelationshipType.IMPORTS, RelationshipType.CALLS, RelationshipType.EXTENDS,
        RelationshipType.IMPLEMENTS, RelationshipType.RETURNS, RelationshipType.USES,
    }
    seed_ids = changed_symbols | {files[path].id for path in changed_paths if path in files}
    frontier = set(seed_ids)
    seen = set(seed_ids)
    for depth in range(2):
        next_frontier = set()
        related = []
        for edge in graph.relationships:
            if edge.type not in relevant_edges or edge.confidence < 1 or edge.resolution_method.startswith("unresolved"):
                continue
            if edge.source_id not in nodes or edge.target_id not in nodes:
                continue
            if edge.source_id in frontier:
                neighbor, seed, direction = nodes[edge.target_id], nodes[edge.source_id], "Dependency of"
            elif edge.target_id in frontier:
                neighbor, seed, direction = nodes[edge.source_id], nodes[edge.target_id], "Depends on"
            else:
                continue
            if neighbor.id not in seen:
                next_frontier.add(neighbor.id)
            if neighbor.id not in seed_ids:
                related.append((neighbor, seed, direction, edge))
        resolved_paths = {node.path for node, _, _, _ in related if node.type != NodeType.FILE}
        for neighbor, seed, direction, edge in related:
            if neighbor.type == NodeType.FILE and neighbor.path in resolved_paths:
                continue
            relation = f"{direction} {seed.path}::{seed.name} via {edge.type.value}"
            if edge.location:
                relation += f" at {edge.location.path}:{edge.location.start_line}"
            priority = (109 if is_test_path(neighbor.path) else 94) - depth * 12
            if neighbor.type != NodeType.FILE:
                add_node(neighbor, priority + 3, relation)
            elif is_test_path(neighbor.path) or neighbor.path not in changed_paths:
                add_node(neighbor, priority, relation)
        if not next_frontier:
            break
        seen.update(next_frontier)
        frontier = next_frontier

    terms = task_terms(task)
    if terms:
        matches = []
        for node in nodes.values():
            overlap = terms & task_terms(f"{node.name} {node.path} {node.metadata.get('purpose') or ''}")
            if overlap:
                matches.append((len(overlap), node, overlap))
        for count, node, overlap in sorted(matches, key=lambda item: (-item[0], item[1].path, item[1].name))[:120]:
            boost = 5 if is_test_path(node.path) else 0
            add_node(node, 35 + min(count, 5) * 5 + boost, "Task terms: " + ", ".join(sorted(overlap)))

    # A conventionally named test can still matter when its dependency is dynamic.
    stems = {
        Path(path).stem.casefold() for path in changed_paths
        if not is_test_path(path) and len(Path(path).stem) > 2
    }
    for path, node in sorted(files.items()):
        if is_test_path(path):
            name = Path(path).stem.casefold()
            for suffix in (".test", ".spec", "_test"):
                name = name.removesuffix(suffix)
            if name.removeprefix("test_") in stems:
                add_node(node, 82, "Test filename matches a changed module")

    relevant_paths = {item.path for item in candidates.values()}
    for edge in graph.relationships:
        if edge.type != RelationshipType.IMPORTS or not edge.location:
            continue
        destination = nodes.get(edge.target_id)
        if destination and edge.location.path in relevant_paths and destination.path in relevant_paths:
            start = edge.location.start_line
            add(edge.location.path, start, edge.location.end_line, 80, f"Import of {destination.path}")

    return sorted(candidates.values(), key=lambda item: (-item.priority, item.path, item.start_line, item.end_line or 0))
