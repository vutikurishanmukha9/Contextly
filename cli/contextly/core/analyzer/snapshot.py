from pathlib import Path

from pydantic import BaseModel

from ...types.models import RepositoryKnowledge
from ...utils.paths import safe_resolve


class AnalysisSnapshot(BaseModel):
    """The graph and rendered architecture document published as one generation."""

    knowledge: RepositoryKnowledge
    context: str
    generation_id: str = ""


def snapshot_path(root: Path) -> Path:
    return safe_resolve(root / ".contextly" / "analysis.json", root)
