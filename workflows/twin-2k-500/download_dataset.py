#!/usr/bin/env python3
"""Download official Twin-2K-500 Parquet shards needed for the requested PIDs."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
DEFAULT_OUTPUT = HERE.parents[1] / ".runtime" / "twin-2k-500" / "raw"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download(curl, base_url, output, relative_path, expected):
    destination = output / relative_path
    if destination.is_file() and sha256(destination) == expected:
        print(f"Verified existing {destination}", flush=True)
        return

    destination.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {relative_path}", flush=True)
    with TemporaryDirectory(prefix=".download-", dir=destination.parent) as temporary:
        staged = Path(temporary) / destination.name
        subprocess.run(
            [curl, "--fail", "--location", "--silent", "--show-error", "--retry", "3",
             "--connect-timeout", "20", "--output", str(staged), f"{base_url}/{relative_path}"],
            check=True,
        )
        if sha256(staged) != expected:
            raise ValueError(f"SHA-256 mismatch for {relative_path}")
        staged.replace(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--pid", type=int, action="append", help="participant ID, repeat to select several")
    selection.add_argument("--all", action="store_true", help="download all 14 Parquet shards")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="directory for the Parquet data")
    args = parser.parse_args()

    try:
        manifest = json.loads((HERE / "dataset_manifest.json").read_text(encoding="utf-8"))
        requested = set(args.pid or [])
        available = {pid for shard in manifest["shards"] for pid in shard["pids"]}
        if missing := requested - available:
            parser.error("PIDs not in this dataset revision: " + ", ".join(map(str, sorted(missing))))
        selected = [shard for shard in manifest["shards"] if args.all or requested.intersection(shard["pids"])]
        curl = shutil.which("curl")
        if curl is None:
            parser.error("curl is required and must be available on PATH")

        base_url = f'https://huggingface.co/datasets/{manifest["dataset"]}/resolve/{manifest["revision"]}'
        for shard in selected:
            for relative_path, expected in shard["sha256"].items():
                download(curl, base_url, args.output, relative_path, expected)
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"curl failed with exit code {error.returncode}. Rerun to retry incomplete downloads.\n")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{error}\n")

    print(f"Parquet data ready at {args.output.resolve()}")


if __name__ == "__main__":
    main()
