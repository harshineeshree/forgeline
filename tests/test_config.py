import pydantic
import pytest

from forgeline.config import config_hash, load_config


def test_defaults_load_without_file():
    cfg = load_config()
    assert cfg.model == "claude-opus-5-5" and cfg.max_tokens == 16000
    assert cfg.roles["coder"].effort == "high" and cfg.roles["coder"].max_turns == 40
    assert cfg.pipeline.max_attempts == 3 and cfg.risk.threshold == 0.35
    assert abs(sum(cfg.risk.weights.values()) - 1.0) < 1e-9


def test_toml_deep_merge_and_dotted_overrides(tmp_path):
    p = tmp_path / "f.toml"
    p.write_text('[pipeline]\nmax_attempts = 2\n[roles.coder]\neffort = "medium"\n', encoding="utf-8")
    cfg = load_config(p, overrides={"pipeline.planner": False})
    assert cfg.pipeline.max_attempts == 2 and cfg.pipeline.planner is False
    assert cfg.roles["coder"].effort == "medium" and cfg.roles["coder"].max_turns == 40
    assert cfg.roles["tester"].effort == "high"


def test_unknown_key_rejected(tmp_path):
    p = tmp_path / "f.toml"
    p.write_text("[pipeline]\nplannerr = true\n", encoding="utf-8")
    with pytest.raises(pydantic.ValidationError):
        load_config(p)


def test_weights_must_sum_to_one():
    with pytest.raises(pydantic.ValidationError):
        load_config(overrides={"risk.weights.lines": 0.9})


def test_config_hash_is_stable_and_sensitive():
    assert config_hash(load_config()) == config_hash(load_config())
    assert config_hash(load_config()) != config_hash(load_config(overrides={"pipeline.reviewer": False}))
    assert len(config_hash(load_config())) == 12


def test_override_through_a_scalar_is_a_type_error():
    with pytest.raises(TypeError, match="model"):
        load_config(overrides={"model.name": "x"})


def test_default_pricing_covers_the_gemini_model():
    price = load_config().pricing["gemini-3.1-pro-preview"]
    assert (price.input, price.output, price.cache_write) == (2.00, 12.00, 0.0)


def test_default_pricing_covers_the_free_tier_gemini_flash_model():
    price = load_config().pricing["gemini-3.8-flash"]
    assert (price.input, price.output, price.cache_read, price.cache_write) == (1.50, 7.50, 0.15, 0.0)


def test_default_pricing_covers_gemini_flash_lite():
    price = load_config().pricing["gemini-3.5-flash-lite"]
    assert (price.input, price.output, price.cache_read, price.cache_write) == (0.30, 2.50, 0.03, 0.0)
