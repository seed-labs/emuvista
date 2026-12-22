"""Map selection shared by H40 and E99."""

from pathlib import Path


def default_map(directory: Path) -> Path:
    """Prefer the caller's local map and share one bundled example."""
    local = directory / "map.json"
    return local if local.exists() else Path(__file__).with_name("map.example.json")
