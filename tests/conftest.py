from pathlib import Path
from typing import Any

import pytest

from harness.config import ExperimentConfig


@pytest.fixture
def config_data(tmp_path: Path) -> dict[str, Any]:
    return {
        "spec_version": "1.0.0-rc3",
        "base_seed": 20260101,
        "order_seed": 20260102,
        "bootstrap_seed": 20260101,
        "bootstrap_B": 100,
        "conditions": {
            "primary": {"temperature": 0.7, "top_p": 0.95, "runs_per_query": 3},
            "floor": {"temperature": 0, "top_p": 1, "runs_per_query": 2},
        },
        "sampling_extras": {"top_k": 0, "min_p": 0, "repeat_penalty": 1},
        "limits": {"max_tokens": 512, "max_tokens_reasoning": 2048},
        "execution": {
            arm: {
                "concurrency": 1,
                "timeout_s": 1,
                "max_retries": 2,
                "backoff_base_s": 2,
                "jitter": 0,
                "rpm_cap": None,
            }
            for arm in ("local", "hosted")
        },
        "figures": {"A_min": 0.5, "C_min": 70, "G_max": 400, "pareto_min_points": 8},
        "models_file": "tests/fixtures/models.yaml",
        "demo": True,
        "paths": {
            "corpus": "tests/fixtures/corpus",
            "queries": "tests/fixtures/queries.yaml",
            "gold": "tests/fixtures/gold.yaml",
            "canaries": "tests/fixtures/canaries.yaml",
            "system_instruction": "configs/system_instruction.txt",
            "db": str(tmp_path / "runs.sqlite"),
            "exports": str(tmp_path / "exports"),
            "figures": str(tmp_path / "figures"),
        },
        "models": [
            {
                "id": "synthetic/test",
                "arm": "local",
                "backend": "synthetic",
                "endpoint": "synthetic://test",
                "served_name": "test",
                "quant": None,
                "num_ctx": 8192,
                "prompt_cache": True,
                "reasoning": {},
                "request_overrides": {},
                "synthetic": {
                    "stay_probability": 0.9,
                    "format_fail_rate": 0,
                    "invalid_doc_rate": 0,
                    "mean_tokens": 50,
                },
            }
        ],
    }


@pytest.fixture
def cfg(config_data: dict[str, Any]) -> ExperimentConfig:
    return ExperimentConfig.model_validate(config_data)
