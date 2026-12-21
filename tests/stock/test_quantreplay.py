"""Check the QuantReplay references emitted by the example compilers without Docker."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]
H24 = ROOT / "examples/H24_stock_market/scenario.py"
H99 = ROOT / "examples/H99_virtual_world/virtual_world.py"
IMAGES = {
    "quantreplay": "deploy_marketsim",
    "quantreplay-db": "postgres_marketsim",
    "quantreplay-liquibase": "liquibase",
}


class QuantReplayTests(unittest.TestCase):
    def compile_stock(self, script, *args):
        with TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            result = subprocess.run(
                [sys.executable, str(script), "--output", str(output), *args],
                cwd=ROOT, env={**os.environ, "TMPDIR": directory},
                capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(result.returncode, 0, result.stderr[-2000:])
            services = yaml.safe_load((output / "docker-compose.yml").read_text())["services"]
            return {service["labels"]["org.emuvista.component"]: service
                    for service in services.values()
                    if service.get("labels", {}).get("org.emuvista.bundle") == "StockBundle"}

    def test_demo_and_shared_world_use_the_same_pins(self):
        demo = self.compile_stock(H24, "--smoke")
        world = self.compile_stock(H99, "--topology", "compact", "--services", "stock")
        for role, repository in IMAGES.items():
            image = demo[role]["image"]
            self.assertRegex(image, rf"^ghcr\.io/quod-financial/{repository}@sha256:[0-9a-f]{{64}}$")
            self.assertEqual(image, world[role]["image"])
            self.assertEqual(demo[role]["platform"], "linux/amd64")
        self.assertIn("random_orders_enabled = FALSE", demo["quantreplay-config"]["command"][-1])
        self.assertNotIn("quantreplay-config", world)

    def test_explicit_tag_overrides_the_whole_set(self):
        demo = self.compile_stock(H24, "--smoke", "--quantreplay-tag", "candidate")
        for role, repository in IMAGES.items():
            self.assertEqual(demo[role]["image"], f"ghcr.io/quod-financial/{repository}:candidate")
