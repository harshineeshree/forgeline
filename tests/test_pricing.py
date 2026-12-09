import pytest

from forgeline.pricing import cost_usd


def test_cost_with_cache(cfg):
    assert cost_usd(cfg.pricing, "claude-opus-5-5", 1_000_000, 100_000, 2_000_000, 0) == pytest.approx(6.40)


def test_unknown_model_priced_as_default(cfg, caplog):
    assert cost_usd(cfg.pricing, "fallback-x", 1_000_000, 0, 0, 0) == pytest.approx(4.00)
    assert "fallback-x" in caplog.text
