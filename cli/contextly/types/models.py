from __future__ import annotations
from typing import Dict, List, Any, Optional
from enum import Enum
from pydantic import BaseModel, Field

class LanguageScanResult(BaseModel):
    primary: str = Field(..., description="The primary language of the repository")
    breakdown: Dict[str, int] = Field(default_factory=dict, description="Extension breakdown counts")

class DependencyScanResult(BaseModel):
    npm: List[str] = Field(default_factory=list, description="List of NPM dependencies")
    python: List[str] = Field(default_factory=list, description="List of Python dependencies")

class FrameworkScanResult(BaseModel):
    frontend: List[str] = Field(default_factory=list)
    backend: List[str] = Field(default_factory=list)

class Pattern(BaseModel):
    name: str
    category: str
    confidence: float
    description: str
    source: str = "discovered"

class PatternScanResult(BaseModel):
    patterns: List[Pattern] = Field(default_factory=list)

class MemoryRule(BaseModel):
    id: str = Field(..., max_length=100)
    name: Optional[str] = Field(default=None, max_length=200)
    category: str = Field(..., max_length=100)
    rule: str = Field(..., max_length=5000)
    confidence: float
    source: str = Field(..., max_length=100)
    created_at: str = Field(..., max_length=50)

class ProjectMemory(BaseModel):
    rules: List[MemoryRule] = Field(default_factory=list)

class RepositoryIntelligence(BaseModel):
    language: LanguageScanResult
    dependencies: DependencyScanResult
    frameworks: FrameworkScanResult
    patterns: PatternScanResult = Field(default_factory=PatternScanResult)
    memory: ProjectMemory = Field(default_factory=ProjectMemory)

    def get_deduplicated_patterns(self) -> List[Pattern]:
        saved_tuples = {(r.category, r.name) for r in self.memory.rules if r.name}
        saved_descriptions = {r.rule for r in self.memory.rules if not r.name}
        
        filtered_patterns = []
        for p in self.patterns.patterns:
            if (p.category, p.name) in saved_tuples:
                continue
            if p.description in saved_descriptions:
                continue
            filtered_patterns.append(p)
        return filtered_patterns

# --- Knowledge Graph Schema (V2) ---

class Discovery(BaseModel):
    name: str
    confidence: float
    evidence: List[str]
    generated_by: str = "UnknownScanner"

class RepositoryCapability(BaseModel):
    capability: str
    confidence: float
    evidence: List[str]
    node_ids: List[str] = Field(default_factory=list)

class NodeType(str, Enum):
    FILE = "FILE"
    CLASS = "CLASS"
    FUNCTION = "FUNCTION"
    INTERFACE = "INTERFACE"
    SCHEMA = "SCHEMA"
    ENUM = "ENUM"
    UNRESOLVED_EXTERNAL = "UNRESOLVED_EXTERNAL"
    COMPONENT = "COMPONENT"
    SERVICE = "SERVICE"
    STORE = "STORE"
    ROUTE = "ROUTE"
    CONTROLLER = "CONTROLLER"
    REPOSITORY = "REPOSITORY"
    MODEL = "MODEL"
    UNKNOWN = "UNKNOWN"

class KnowledgeNode(BaseModel):
    id: str
    type: NodeType
    name: str
    path: str
    metadata: Dict[str, Any] = Field(default_factory=dict)

class RelationshipType(str, Enum):
    IMPORTS = "IMPORTS"
    CALLS = "CALLS"
    USES = "USES"
    EXTENDS = "EXTENDS"
    IMPLEMENTS = "IMPLEMENTS"
    CONTAINS = "CONTAINS"
    DEPENDS_ON = "DEPENDS_ON"
    RETURNS = "RETURNS"

class SourceLocation(BaseModel):
    path: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)

class Relationship(BaseModel):
    source_id: str
    target_id: str
    type: RelationshipType
    confidence: float = 1.0
    resolution_method: str = "imported_symbol"
    location: Optional[SourceLocation] = None

class KnowledgeGraph(BaseModel):
    nodes: List[KnowledgeNode] = Field(default_factory=list)
    relationships: List[Relationship] = Field(default_factory=list)

class DomainType(str, Enum):
    DOMAIN = "DOMAIN"
    SHARED = "SHARED"
    INFRASTRUCTURE = "INFRASTRUCTURE"

class DomainKnowledge(BaseModel):
    id: str
    name: str
    type: DomainType
    node_ids: List[str] = Field(default_factory=list)

class TechnologyKnowledge(BaseModel):
    frameworks: List[str] = Field(default_factory=list)
    languages: List[str] = Field(default_factory=list)
    libraries: List[str] = Field(default_factory=list)

class ArchitectureKnowledge(BaseModel):
    primary_pattern: Discovery
    pattern_candidates: List[Discovery] = Field(default_factory=list)
    layers: List[Discovery] = Field(default_factory=list)

class RepositoryKnowledge(BaseModel):
    repository_hash: str
    scope: str = "."
    generated_at: str
    contextly_version: str
    technologies: TechnologyKnowledge
    architecture: ArchitectureKnowledge
    capabilities: List[RepositoryCapability] = Field(default_factory=list)
    domains: List[DomainKnowledge] = Field(default_factory=list)
    graph: KnowledgeGraph
