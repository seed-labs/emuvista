#!/usr/bin/env python3
"""Export official Twin-2K-500 question/answer records and personas by participant."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / ".runtime" / "twin-2k-500" / "raw"
OUTPUT = ROOT / ".runtime" / "twin-2k-500" / "exports"
PERSONA_JSON = "wave1_3_persona_json"
FIRST_ANSWERS = "wave4_Q_wave1_3_A"
RETEST_ANSWERS = "wave4_Q_wave4_A"


def shards(directory):
    paths = sorted((directory / "chunks").glob("*.parquet"))
    if not paths:
        raise ValueError(f"No Parquet shards found in {directory / 'chunks'}")
    return paths


def select_shards(parquet, paths, requested):
    """Find matching shards using the PID column before reading survey data."""
    selected = {}
    found = set()
    for path in paths:
        pids = [int(value) for value in parquet.read_table(path, columns=["pid"])["pid"].to_pylist()]
        matched = [pid for pid in pids if requested is None or pid in requested]
        for pid in matched:
            if pid in found:
                raise ValueError(f"Duplicate PID {pid} in input shards")
            found.add(pid)
        if matched:
            selected[path] = set(matched)
    if requested and (missing := requested - found):
        raise ValueError("PIDs not found: " + ", ".join(map(str, sorted(missing))))
    if not found:
        raise ValueError("No participants found in input shards")
    return selected, found


def rows(parquet, selection, columns):
    for path, pids in selection.items():
        for batch in parquet.ParquetFile(path).iter_batches(batch_size=32, columns=["pid", *columns]):
            for row in batch.to_pylist():
                pid = int(row["pid"])
                if pid in pids:
                    yield pid, row


def decode_blocks(row, field):
    value = row[field]
    return json.loads(value) if isinstance(value, str) else value


def payloads(pid, row, summary):
    blocks = decode_blocks(row, PERSONA_JSON)
    if not isinstance(blocks, list) or not blocks:
        raise ValueError(f"PID {pid} has no non-holdout persona blocks")
    documents = {
        "persona.json": {
            "pid": pid,
            "persona_summary": summary,
        },
        "answers.json": {
            "pid": pid,
            PERSONA_JSON: blocks,
            FIRST_ANSWERS: decode_blocks(row, FIRST_ANSWERS),
            RETEST_ANSWERS: decode_blocks(row, RETEST_ANSWERS),
        },
    }
    return {
        name: json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        for name, value in documents.items()
    }


def write_participant(directory, files):
    """Publish a PID directory or update its persona while preserving its answers."""
    with TemporaryDirectory(prefix=f".{directory.name}-", dir=directory.parent) as temporary:
        staging = Path(temporary)
        for name, content in files.items():
            (staging / name).write_bytes(content.encode("utf-8"))
        if not directory.exists():
            staging.rename(directory)
            return
        answers = directory / "answers.json"
        if answers.exists():
            if answers.read_bytes() != (staging / answers.name).read_bytes():
                raise ValueError(f"Existing output differs: {answers}. Choose another --output directory.")
        else:
            answers.hardlink_to(staging / answers.name)
        (staging / "persona.json").replace(directory / "persona.json")


def positive_pid(value):
    pid = int(value)
    if pid < 1:
        raise argparse.ArgumentTypeError("PID must be positive")
    return pid


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--pid", type=positive_pid, action="append", help="participant ID, repeat to export several")
    mode.add_argument("--all", action="store_true", help="export every participant in the local dataset")
    parser.add_argument("--source", type=Path, default=DATA,
                        help="dataset directory with wave_split and full_persona")
    parser.add_argument("--output", type=Path, default=OUTPUT, help="parent directory for pidNNN folders")
    parser.add_argument("--check", action="store_true", help="check local shards and PID selection without writing files")
    args = parser.parse_args()

    try:
        import pyarrow.parquet as parquet
    except ImportError:
        parser.exit(1, f'Install pyarrow for {sys.executable} with: python -m pip install --only-binary=:all: "pyarrow>=14"\n')

    try:
        requested = set(args.pid) if args.pid else None
        selection, pids = select_shards(parquet, shards(args.source / "wave_split"), requested)
        print(f"Found {len(pids)} participant(s) in {len(selection)} local shard(s) under {args.source.resolve()}",
              flush=True)
        selected_full, _ = select_shards(parquet, shards(args.source / "full_persona"), pids)
        summaries = {pid: row["persona_summary"] for pid, row in rows(
            parquet, selected_full, ["persona_summary"]
        )}
        if missing := sorted(pid for pid in pids
                             if not isinstance(summaries.get(pid), str) or not summaries[pid].strip()):
            raise ValueError("Missing official persona summaries for PIDs: " + ", ".join(map(str, missing)))
        if args.check:
            print(f"Found {len(summaries)} official persona summaries.")
            print(f"Output would be written to {args.output.resolve()}")
            return
        args.output.mkdir(parents=True, exist_ok=True)
        grouped = {}
        for directory in sorted(args.output.glob("pid*-pid*/pid*")):
            if directory.is_dir():
                grouped.setdefault(directory.name, []).append(directory)
        columns = [PERSONA_JSON, FIRST_ANSWERS, RETEST_ANSWERS]
        count = 0
        for count, (pid, row) in enumerate(rows(parquet, selection, columns), 1):
            flat = args.output / f"pid{pid}"
            destinations = grouped.get(flat.name, [])
            if flat.exists() or not destinations:
                destinations = [*destinations, flat]
            files = payloads(pid, row, summaries[pid])
            for directory in destinations:
                write_participant(directory, files)
            if count % 100 == 0 and count < len(pids):
                print(f"Exported {count}/{len(pids)} participant(s)", flush=True)
        if count != len(pids):
            raise ValueError(f"Expected {len(pids)} participants, exported {count}")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Exported {count} participant(s) to {args.output.resolve()}")


if __name__ == "__main__":
    main()
