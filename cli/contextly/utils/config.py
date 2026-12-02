import yaml
from pathlib import Path
from typing import Dict, Any, Optional, List
from pydantic import BaseModel, Field, model_validator

class ProjectConfig(BaseModel):
    name: str = ""

class DepthLimitsConfig(BaseModel):
    analyzer: int = Field(6, ge=0)
    generator_tree: int = Field(4, ge=0)
    max_tree_breadth: int = Field(50, ge=0)
    scanners: int = Field(4, ge=0)
    discovery: int = Field(4, ge=0)

class PackerConfig(BaseModel):
    max_file_size_mb: float = Field(5.0, gt=0, allow_inf_nan=False)

class StackConfig(BaseModel):
    frontend: str = ""
    backend: str = ""
    languages: List[str] = Field(default_factory=list)
    frameworks: List[str] = Field(default_factory=list)

class AIConfig(BaseModel):
    preferredModel: str = "claude"

class ContextlyConfig(BaseModel):
    project: ProjectConfig = Field(default_factory=ProjectConfig)
    depth_limits: DepthLimitsConfig = Field(default_factory=DepthLimitsConfig)
    packer: PackerConfig = Field(default_factory=PackerConfig)
    stack: StackConfig = Field(default_factory=StackConfig)
    profiles: Dict[str, List[str]] = Field(default_factory=dict)
    rules: List[str] = Field(default_factory=list)
    ai: AIConfig = Field(default_factory=AIConfig)

    @model_validator(mode="before")
    @classmethod
    def pre_validate(cls, values: Any) -> Any:
        if not isinstance(values, dict):
            return {}
        cleaned = {}
        for k, v in values.items():
            if v is None:
                if k == "rules":
                    cleaned[k] = []
                else:
                    cleaned[k] = {}
            else:
                cleaned[k] = v
        return cleaned

def load_config(root_dir: Path) -> Optional[Dict[str, Any]]:
    """Loads the .contextly/config.yaml file if it exists."""
    config_path = root_dir / ".contextly" / "config.yaml"
    if not config_path.exists():
        return None
        
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    except (yaml.YAMLError, ValueError):
        return None

def load_config_model(root_dir: Path) -> ContextlyConfig:
    """Loads and validates the .contextly/config.yaml file into ContextlyConfig."""
    config_path = root_dir / ".contextly" / "config.yaml"
    if not config_path.exists():
        return ContextlyConfig()
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
            if not isinstance(data, dict):
                return ContextlyConfig()
            return ContextlyConfig.model_validate(data)
    except (yaml.YAMLError, ValueError) as e:
        from .exceptions import ConfigurationError
        raise ConfigurationError(f"Configuration Error in .contextly/config.yaml:\n{e}") from e
    except Exception as e:
        import pydantic
        if isinstance(e, pydantic.ValidationError):
            from .exceptions import ConfigurationError
            raise ConfigurationError(f"Configuration Error in .contextly/config.yaml:\n{e}") from e
        # Let OSError (e.g. PermissionError) bubble up instead of silently masking it
        raise
