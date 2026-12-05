# Export Twin-2K-500 participant records

Export persona summaries and survey answers for selected participants from
[Twin-2K-500](https://huggingface.co/datasets/LLM-Digital-Twin/Twin-2K-500).
The workflow runs outside the simulation. It uses `curl` to download Parquet
files and PyArrow to extract records by participant ID (PID).

Run the commands below from the repository root. For the single-participant
walkthrough tested on Ubuntu, see the [PID 574 example](../../docs/twin-2k-500.md).

## Prepare the Python environment

Use Python 3.10–3.14 with `curl` on your path. In your active Python
environment, install the PyArrow wheel used in the Ubuntu example.

```sh
python -m pip install --only-binary=:all: "pyarrow==22.0.0"
```

## Download and export participants

Pass the same PIDs to both commands. Repeat `--pid` to select several people.

```sh
python workflows/twin-2k-500/download_dataset.py --pid 574 --pid 575
python workflows/twin-2k-500/extract_pids.py --pid 574 --pid 575
```

The [manifest](dataset_manifest.json) pins the Hugging Face revision and maps
each PID to a pair of files in `wave_split` and `full_persona`. The downloader
fetches each required file in full, verifies its SHA-256, and stores it under
`.runtime/twin-2k-500/raw/`. Participants in the same shard share a download.
Rerunning the command reuses verified files.

If you already have the Parquet files, pass their parent directory to the
exporter with `--source`. It should contain `wave_split/chunks/` and
`full_persona/chunks/`. Add `--check` to verify the selection before writing
the JSON files.

## Export all participants

Download all 14 shards (about 392 MB), then export all 2,058 participants.
The exporter's `--all` processes the shards available locally.

```sh
python workflows/twin-2k-500/download_dataset.py --all
python workflows/twin-2k-500/extract_pids.py --all
```

## Use the outputs

Each participant gets a directory under `.runtime/twin-2k-500/exports/`.

| File | Contents |
| --- | --- |
| `persona.json` | PID and the official `persona_summary` from `full_persona`. |
| `answers.json` | PID, persona question-and-answer blocks from waves 1–3, and the initial and retest answers to the holdout questions. |

Pass `--output` to the exporter to choose another destination. Git ignores
the default `.runtime/` directory.
