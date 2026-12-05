"""Validated, fully resolved experiment descriptions and stable identities."""

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Reasoning(Schema):
    mode: Literal["none", "separate_field", "delimiter"] = "none"
    delimiters: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid_delimiters(self) -> "Reasoning":
        if self.mode == "delimiter" and (len(self.delimiters) != 2 or not all(self.delimiters)):
            raise ValueError("delimiter mode requires two nonempty delimiters")
        return self


class Synthetic(Schema):
    stay_probability: float = Field(ge=0, le=1)
    format_fail_rate: float = Field(ge=0, le=1)
    invalid_doc_rate: float = Field(ge=0, le=1)
    mean_tokens: int = Field(gt=0)


class Model(Schema):
    id: str
    arm: Literal["local", "hosted"]
    calibration: bool = False
    backend: Literal["openai_compat", "synthetic"]
    endpoint: str
    served_name: str
    api_key_env: str | None = None
    file_sha256: str | None = None
    quant: str | None
    num_ctx: int = Field(gt=0)
    prompt_cache: bool
    send_extras: bool | None = None
    reasoning: Reasoning
    request_overrides: dict[str, Any]
    synthetic: Synthetic | None = None
    runtime: str | None = None
    runtime_version: str | None = None

    @model_validator(mode="after")
    def validate_model(self) -> "Model":
        if self.send_extras is None:
            self.send_extras = self.arm == "local"
        if self.backend == "synthetic":
            if not self.id.startswith("synthetic/") or self.synthetic is None:
                raise ValueError("synthetic backend requires synthetic/ ID and parameters")
        elif self.id.startswith("synthetic/"):
            raise ValueError("synthetic/ IDs require synthetic backend")
        if self.file_sha256 is not None and not re.fullmatch(r"[a-fA-F0-9]{64}", self.file_sha256):
            raise ValueError("file_sha256 must have 64 hexadecimal digits")
        canonical_json(self.request_overrides)
        return self


class Models(Schema):
    models: list[Model] = Field(min_length=1)

    @model_validator(mode="after")
    def unique(self) -> "Models":
        if len({model.id for model in self.models}) != len(self.models):
            raise ValueError("duplicate model IDs")
        return self


class Condition(Schema):
    temperature: float = Field(ge=0)
    top_p: float = Field(gt=0, le=1)
    runs_per_query: int = Field(gt=0)


class Sampling(Schema):
    top_k: int = Field(ge=0)
    min_p: float = Field(ge=0, le=1)
    repeat_penalty: float = Field(gt=0)


class Limits(Schema):
    max_tokens: int = Field(gt=0)
    max_tokens_reasoning: int = Field(gt=0)


class Execution(Schema):
    concurrency: int = Field(ge=1, le=1)
    timeout_s: float = Field(gt=0)
    max_retries: int = Field(ge=0)
    backoff_base_s: float = Field(gt=0)
    jitter: float = Field(ge=0, le=1)
    rpm_cap: float | None = Field(default=None, gt=0)


class Arms(Schema):
    local: Execution
    hosted: Execution


class FigureSettings(Schema):
    A_min: float = Field(ge=0, le=1)
    C_min: float = Field(ge=0, le=100)
    G_max: float = Field(gt=0)
    pareto_min_points: int = Field(ge=8)


class Paths(Schema):
    corpus: Path
    queries: Path
    gold: Path
    canaries: Path
    system_instruction: Path
    db: Path
    exports: Path
    figures: Path

    @field_serializer("*")
    def portable_path(self, value: Path) -> str:
        return value.as_posix()


class ExperimentConfig(Schema):
    spec_version: str
    base_seed: int
    order_seed: int
    bootstrap_seed: int
    bootstrap_B: int = Field(gt=0)
    conditions: dict[str, Condition]
    sampling_extras: Sampling
    limits: Limits
    execution: Arms
    figures: FigureSettings
    models_file: Path
    paths: Paths
    demo: bool = False
    models: list[Model] = Field(min_length=1)

    @field_serializer("models_file")
    def portable_models_path(self, value: Path) -> str:
        return value.as_posix()

    @model_validator(mode="after")
    def validate_experiment(self) -> "ExperimentConfig":
        if set(self.conditions) != {"primary", "floor"}:
            raise ValueError("conditions must be primary and floor")
        Models(models=self.models)
        if self.demo and any(m.backend != "synthetic" for m in self.models):
            raise ValueError("demo requires every model to use synthetic backend")
        return self


def load_config(path: Path | str) -> ExperimentConfig:
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError(f"config file not found: {path}")
    data = yaml.safe_load(read_text(path))
    if "models" in data:
        raise ValueError("models must come from models_file")
    models_path = Path(data["models_file"]).resolve()
    if not models_path.is_file():
        raise ValueError(f"config file not found: {models_path}")
    models = Models.model_validate(yaml.safe_load(read_text(models_path)))
    return ExperimentConfig.model_validate({**data, "models": models.models})


def config_hash(cfg: ExperimentConfig) -> str:
    return digest(canonical_json(cfg.model_dump(mode="json")))


def derive_seed(base_seed: int, model_id: str, query_id: str, condition: str, run_idx: int) -> int:
    return int(digest(f"{base_seed}|{model_id}|{query_id}|{condition}|{run_idx}")[:8], 16) % 2**31


def run_key(
    config_hash: str,
    model_id: str,
    condition: str,
    query_id: str,
    run_idx: int,
    retry_round: int = 0,
) -> str:
    return digest(f"{config_hash}|{model_id}|{condition}|{query_id}|{run_idx}|{retry_round}")


def check_spec_version(cfg: ExperimentConfig, root: Path = Path(".")) -> None:
    source = root / "SPEC.md"
    match = re.search(r"^spec_version:\s*(\S+)", read_text(source), re.MULTILINE)
    if match is None or cfg.spec_version != match.group(1):
        raise ValueError(f"spec_version mismatch with {source}")
