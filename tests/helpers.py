"""Test-only helpers shared across the suite."""

from pathlib import Path


def write(path: Path, text: str) -> Path:
    """Write text with LF line endings, creating parent directories."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")
    return path
