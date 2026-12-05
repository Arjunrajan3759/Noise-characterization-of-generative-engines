import hashlib
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from harness.config import (
    ExperimentConfig,
    Model,
    Models,
    canonical_json,
    check_spec_version,
    config_hash,
    derive_seed,
    digest,
    run_key,
)
from harness.provenance import collect_provenance, total_memory


def test_resolved_config_hash_and_demo(config_data: dict[str, Any]) -> None:
    cfg = ExperimentConfig.model_validate(config_data)
    assert config_hash(cfg) == digest(canonical_json(cfg.model_dump(mode="json")))
    original = config_hash(cfg)
    cfg.models[0].request_overrides["vendor_option"] = 1
    assert config_hash(cfg) != original
    config_data["models"][0].update(id="local/real", backend="openai_compat", synthetic=None)
    with pytest.raises(ValidationError, match="demo"):
        ExperimentConfig.model_validate(config_data)


def test_seed_grid() -> None:
    text = "20260101|local/a|Q01|primary|0"
    expected = int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16) % 2**31
    assert derive_seed(20260101, "local/a", "Q01", "primary", 0) == expected
    seeds = {
        derive_seed(20260101, m, q, c, i)
        for m in ("a", "b", "c")
        for q in ("Q01", "Q02", "Q03")
        for c in ("primary", "floor")
        for i in range(20)
    }
    assert len(seeds) == 360
    assert run_key("cfg", "m", "c", "q", 0, 1) == digest("cfg|m|c|q|0|1")
    assert run_key("cfg", "m", "c", "q", 0) != run_key("cfg", "m", "c", "q", 0, 1)


def test_canonical_order() -> None:
    assert canonical_json({"b": 2, "a": 1}) == canonical_json({"a": 1, "b": 2})


def test_invalid_model() -> None:
    with pytest.raises(ValidationError):
        Model.model_validate({"id": "bad"})
    with pytest.raises(ValidationError):
        Models(models=[])


def test_version_guard(tmp_path: Path) -> None:
    from types import SimpleNamespace

    (tmp_path / "SPEC.md").write_text("spec_version: v1\n", encoding="utf-8")
    check_spec_version(SimpleNamespace(spec_version="v1"), tmp_path)
    with pytest.raises(ValueError, match="mismatch") as error:
        check_spec_version(SimpleNamespace(spec_version="v2"), tmp_path)
    assert str(tmp_path / "SPEC.md") in str(error.value)


def test_provenance() -> None:
    info = collect_provenance(True)
    assert len(info["git_commit"]) == 40
    assert info["environment"]["allow_dirty"] is True
    memory = total_memory()
    assert memory is None or memory > 0
