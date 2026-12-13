"""Factory configuration: `forgeline.toml` plus dotted overrides, validated by Pydantic."""

from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Effort = Literal["low", "medium", "high", "xhigh", "max"]
ROLE_NAMES = ("planner", "tester", "coder", "reviewer")
RISK_WEIGHT_KEYS = ("lines", "files", "coverage_gap", "sast_warnings", "reviewer_major", "attempts")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RoleConfig(_Strict):
    effort: Effort = "high"
    max_turns: int = Field(gt=0)


class PipelineConfig(_Strict):
    planner: bool = True
    tester_first: bool = True
    reviewer: bool = True
    holdout_feedback: Literal["criteria", "none"] = "criteria"
    max_attempts: int = Field(default=3, ge=1)
    feedback_max_chars: int = Field(default=8000, gt=0)
    incident_loop: bool = False


class RiskConfig(_Strict):
    threshold: float = 0.35
    weights: dict[str, float] = Field(
        default_factory=lambda: {
            "lines": 0.20,
            "files": 0.10,
            "coverage_gap": 0.25,
            "sast_warnings": 0.15,
            "reviewer_major": 0.15,
            "attempts": 0.15,
        }
    )
    sensitive_globs: list[str] = Field(
        default_factory=lambda: [
            "app/auth*",
            "app/security*",
            "requirements*.txt",
            "pyproject.toml",
            ".github/*",
            "Dockerfile",
            "app/config.py",
        ]
    )

    @field_validator("weights")
    @classmethod
    def _weights_complete_and_normalised(cls, v: dict[str, float]) -> dict[str, float]:
        if set(v) != set(RISK_WEIGHT_KEYS):
            raise ValueError(f"risk weights must have exactly the keys {sorted(RISK_WEIGHT_KEYS)}")
        if abs(sum(v.values()) - 1.0) > 1e-9:
            raise ValueError(f"risk weights must sum to 1.0, got {sum(v.values()):.6f}")
        return v


class MergeConfig(_Strict):
    auto_merge: bool = True
    require_holdout: bool = True


class SandboxConfig(_Strict):
    exec_timeout_s: int = 120
    test_timeout_s: int = 300
    bash_allowlist: list[str] = Field(
        default_factory=lambda: ["python", "pytest", "ruff", "ls", "cat", "grep", "find", "head", "tail", "wc", "git"]
    )


class SecurityConfig(_Strict):
    enabled: bool = True
    scanner_timeout_s: int = 600


class TargetConfig(_Strict):
    repo_url: str | None = None
    base_ref: str = "main"
    package: str = "app"
    tests_dir: str = "tests"


class PricingEntry(_Strict):
    """USD per 1M tokens."""

    input: float
    output: float
    cache_read: float
    cache_write: float


def _default_roles() -> dict[str, RoleConfig]:
    return {
        "planner": RoleConfig(max_turns=15),
        "tester": RoleConfig(max_turns=30),
        "coder": RoleConfig(max_turns=40),
        "reviewer": RoleConfig(max_turns=15),
    }


def _default_pricing() -> dict[str, PricingEntry]:
    opus = PricingEntry(input=4.00, output=20.00, cache_read=0.20, cache_write=5.00)
    # Gemini: prompts up to 200k tokens; implicit caching has no write charge
    gemini_pro = PricingEntry(input=2.00, output=12.00, cache_read=0.20, cache_write=0.0)
    # standard rates from 2027-01-01 (introductory rates until then are half)
    gemini_flash = PricingEntry(input=1.50, output=7.50, cache_read=0.15, cache_write=0.0)
    gemini_flash_lite = PricingEntry(input=0.30, output=2.50, cache_read=0.03, cache_write=0.0)
    return {
        "claude-opus-5-5": opus,
        "gemini-3.1-pro-preview": gemini_pro,
        "gemini-3.8-flash": gemini_flash,
        "gemini-3.5-flash-lite": gemini_flash_lite,
        "default": opus.model_copy(),
    }


class FactoryConfig(_Strict):
    model: str = "claude-opus-5-5"
    max_tokens: int = 16000
    run_budget_usd: float = 5.0
    roles: dict[str, RoleConfig] = Field(default_factory=_default_roles)
    pipeline: PipelineConfig = Field(default_factory=PipelineConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    merge: MergeConfig = Field(default_factory=MergeConfig)
    sandbox: SandboxConfig = Field(default_factory=SandboxConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    target: TargetConfig = Field(default_factory=TargetConfig)
    pricing: dict[str, PricingEntry] = Field(default_factory=_default_pricing)
    runs_dir: Path = Path("runs")
    db_path: Path = Path("runs/forgeline.db")

    @field_validator("roles")
    @classmethod
    def _exact_roles(cls, v: dict[str, RoleConfig]) -> dict[str, RoleConfig]:
        if set(v) != set(ROLE_NAMES):
            raise ValueError(f"roles must have exactly the keys {list(ROLE_NAMES)}")
        return v

    @field_validator("pricing")
    @classmethod
    def _has_default_price(cls, v: dict[str, PricingEntry]) -> dict[str, PricingEntry]:
        if "default" not in v:
            raise ValueError("pricing must include a 'default' entry")
        return v


def _deep_merge(dst: dict[str, Any], src: dict[str, Any]) -> None:
    for key, value in src.items():
        if isinstance(value, dict) and isinstance(dst.get(key), dict):
            _deep_merge(dst[key], value)
        else:
            dst[key] = value


def _set_dotted(data: dict[str, Any], dotted_key: str, value: Any) -> None:
    *parents, leaf = dotted_key.split(".")
    node = data
    for part in parents:
        node = node.setdefault(part, {})
        if not isinstance(node, dict):
            raise TypeError(f"cannot override {dotted_key!r}: {part!r} is not a table")
    node[leaf] = value


def load_config(path: Path | None = None, overrides: dict[str, Any] | None = None) -> FactoryConfig:
    """Defaults, deep-merged with a TOML file, then dotted overrides (e.g. ``"pipeline.planner": False``)."""
    data = FactoryConfig().model_dump(mode="json")
    if path is not None:
        with open(path, "rb") as f:
            _deep_merge(data, tomllib.load(f))
    for key, value in (overrides or {}).items():
        _set_dotted(data, key, value)
    return FactoryConfig.model_validate(data)


def config_hash(cfg: FactoryConfig) -> str:
    """Short, stable fingerprint of a config, stored with every run."""
    canonical = json.dumps(cfg.model_dump(mode="json"), sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
