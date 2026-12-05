# Export Twin-2K-500 participant 574

This example uses the [Twin-2K-500 workflow](../workflows/twin-2k-500/) to
prepare one participant's persona summary and survey answers. From the
repository root, follow the workflow README to install PyArrow in your
active Python environment.

## Download the two shards for PID 574

```sh
python workflows/twin-2k-500/download_dataset.py --pid 574
```

The manifest places PID 574 in shard 001 of both configurations. The command
downloads these two Parquet files (about 56 MB combined) and checks their
SHA-256 hashes. Paths below are relative to `.runtime/twin-2k-500/raw/`.

| File | Used for |
| --- | --- |
| `wave_split/chunks/wave_persona_chunk_001.parquet` | Survey question-and-answer blocks |
| `full_persona/chunks/persona_chunk_001.parquet` | Official persona summary |

## Export the participant

```sh
python workflows/twin-2k-500/extract_pids.py --pid 574
```

The exporter selects PID 574 from the downloaded shards and creates
`.runtime/twin-2k-500/exports/pid574/`. Check the PID in both exports
from the repository root.

```sh
python - <<'PY'
import json
from pathlib import Path

directory = Path(".runtime/twin-2k-500/exports/pid574")
for name in ("persona.json", "answers.json"):
    record = json.loads((directory / name).read_text(encoding="utf-8"))
    assert record["pid"] == 574, name
    print(name, record["pid"])
PY
```

The check prints `persona.json 574` and `answers.json 574`.
