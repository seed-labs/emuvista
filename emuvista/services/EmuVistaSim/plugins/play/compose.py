"""Compose commands for running Play deployments."""

import json
import os
import subprocess

from emuvista.services.EmuVistaSim.plugins.play.deployment import SIM, compose_file


class Compose:
    def __init__(self, path):
        self.path = path
        self.started = False
        self.env = os.environ.copy()
        self.env.pop("COMPOSE_PROJECT_NAME", None)
        self.env.setdefault("BUILDX_BUILDER", "default")
        self.env.pop("LLM_API_KEY", None)

    def __call__(self, *command, capture=False, env=None):
        result = subprocess.run(["docker", "compose", "-f", self.path, *command], cwd=self.path.parent,
                                env=self.env if env is None else {**self.env, **env}, check=True,
                                text=True, stdout=subprocess.PIPE if capture else None)
        return result.stdout.strip() if capture else None

    def services(self):
        return json.loads(self("config", "--format", "json", capture=True))["services"]

    def up(self, targets, timeout=None, *, dependencies=False, env=None):
        self.started = True
        options = [] if dependencies else ["--no-deps"]
        if timeout is not None:
            options.extend(["--wait", "--wait-timeout", str(timeout)])
        try:
            self("up", "-d", "--no-build", "--pull", "never", *options, *targets, env=env)
        except subprocess.CalledProcessError as exc:
            raise RuntimeError("Docker Compose 启动失败。若缺少镜像，请按实验说明准备基础镜像，并在部署目录运行 docker compose build。") from exc


def compiled_world(experiment, output):
    path = compose_file(experiment, output)
    if not path.is_file() or not (path.parent / "sim").is_dir():
        raise ValueError(f"{path.parent} 缺少 {experiment} 部署，请先运行 experiment.py，再在部署目录运行 docker compose build。")
    compose = Compose(path)
    services = compose.services()
    if SIM not in services:
        raise ValueError(f"{path} 缺少 Sim 节点，请重新运行 experiment.py，再在部署目录运行 docker compose build。")
    return compose, services
