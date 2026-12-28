"""Stable names for maps, Compose projects and processes sharing an output directory."""

from hashlib import sha256
from pathlib import Path


def project_name(experiment: str, output: Path) -> str:
    digest = sha256(str(output.expanduser().resolve()).encode()).hexdigest()[:12]
    return f"{experiment.lower()}-{digest}"
