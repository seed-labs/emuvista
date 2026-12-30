"""Resolve operator-selected locations without reading or creating runtime files."""

import os
from pathlib import Path


def state_dir():
    return Path(os.environ.get('H98_DEFENSE_STATE') or '~/.local/state/h98-defense').expanduser().absolute()


def compose_output():
    default = Path(__file__).resolve().parent.parent / 'output'
    return Path(os.environ.get('EMUVISTA_H98_OUTPUT') or default).expanduser().resolve()


def model_file(path=None):
    default = Path('~/.config/h98-defense') / 'model.json'
    return Path(path or os.environ.get('H98_DEFENSE_CONFIG') or default).expanduser()
