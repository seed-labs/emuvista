"""Compile a Play deployment in a private staging directory beside its destination."""

import os
import sys
from contextlib import contextmanager
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

ASN = 171
SIM = f"hnode_{ASN}_emuvistasim"
SIM_IP = f"10.{ASN}.0.78"
CLOCK_IP = f"10.{ASN}.0.79"


def install_game(emu, map_path):
    from seedemu.core import Binding, Filter

    from emuvista.services.EmuVistaSim import EmuVistaSim

    network = emu.getLayer("Base").getAutonomousSystem(ASN)
    network.createHost("emuvistasim").joinNetwork("net0", address=SIM_IP)
    service = EmuVistaSim()
    game = service.install("emuvistasim").setHostname(SIM_IP).setMap(map_path, mount=True).enablePlay()
    emu.addBinding(Binding("emuvistasim", filter=Filter(asn=ASN, nodeName="emuvistasim")))
    emu.addLayer(service)
    return game


def register_resident(game, person, node):
    """Join the shared world before starting the agent on this host."""
    node.appendStartCommand(f'until curl -fsS http://{CLOCK_IP}:8080/time >/dev/null && '
                            f'curl -fsS -X POST http://{SIM_IP}:8088/join >/dev/null; do sleep 2; done')
    public = {key: person[key] for key in ('id', 'name', 'spawn_position', 'mesh_path') if key in person}
    game.addResidentHost(public, node)


def write_speech_key(output, speech_key):
    # The build contexts contain each resident's wallet credentials.
    output.chmod(0o700)
    with os.fdopen(os.open(output / 'speech.key', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as key:
        key.write(speech_key)


def install_shop_loader(host):
    loader = Path(__file__).resolve().parents[1] / 'shop.php'
    host.importFile(str(loader), '/opt/emuvista-shop/loader.php')


def require_seedemu(parser, root):
    if find_spec("seedemu") is None:
        python = root / ".venv/bin/python"
        if python.is_file() and Path(sys.executable) != python:
            os.execv(python, [str(python), *sys.argv])
        parser.error("请使用安装了 seedemu 的 Python 环境编译部署。")


def project_name(experiment, output):
    digest = sha256(str(output.expanduser().resolve()).encode()).hexdigest()[:12]
    return f"{experiment.lower()}-{digest}"


def compose_file(experiment, output):
    path = output.expanduser().resolve() / "docker-compose.yml"
    if not path.exists():
        if path.parent.exists() and any(path.parent.iterdir()):
            raise ValueError(f"{path.parent} 非空且缺少 {experiment} 配置，请用 --output 指定独立目录。")
        return path
    with path.open(encoding="utf-8") as stream:
        if stream.readline().strip() == f"name: {project_name(experiment, path.parent)}":
            return path
    raise ValueError(f"{path} 与当前 {experiment} 部署目录不匹配，请用 --output 指定独立目录。")


def validate_map(map_path, output):
    path = map_path.expanduser().resolve()
    if path.is_relative_to(output.expanduser().resolve()):
        raise ValueError("请将地图放在部署目录之外。")
    if not path.is_file():
        raise ValueError(f"找不到 {path}，请用 --map 指定已有地图。")
    return path


def prepare_deployment(directory, experiment, output=None):
    """Declare local SEED build dependencies and prepare the socket for deployed Sim nodes."""
    import yaml

    path = directory / "docker-compose.yml"
    project = project_name(experiment, output or directory)
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    if SIM in config["services"]:
        (directory / "sim").mkdir(mode=0o700)
    bases = {file.name for file in (path.parent / "dummies").glob("*")}
    for service in config["services"].values():
        context = service.get("build")
        dependencies = bases.intersection(service.get("depends_on", ()))
        if isinstance(context, str) and dependencies:
            service["build"] = {
                "context": context,
                "additional_contexts": {base: f"service:{base}" for base in sorted(dependencies)},
            }
    path.write_text(yaml.safe_dump({"name": project, **config}, sort_keys=False, allow_unicode=True),
                    encoding="utf-8")


@contextmanager
def staged_deployment(experiment, output):
    output = output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "compiled"
        yield stage
        prepare_deployment(stage, experiment, output)
        output.mkdir(mode=0o700, exist_ok=True)
        output.chmod(0o700)
        # Keep unrelated files and roll back replaced entries if publication fails.
        installed = []
        saved = []
        try:
            for entry in stage.iterdir():
                target = output / entry.name
                if target.exists() or target.is_symlink():
                    target.rename(Path(tmp) / entry.name)
                    saved.append(target)
                entry.rename(target)
                installed.append(target)
        except BaseException:
            for target in reversed(installed):
                target.rename(stage / target.name)
            for target in saved:
                (Path(tmp) / target.name).rename(target)
            raise
