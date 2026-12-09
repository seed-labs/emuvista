"""Agent deployment paths and the pinned DSH system profile."""

from pathlib import Path

from seedemu.compiler import DockerImage, Platform
from seedemu.core import BaseSystem, SystemProfile

ROOT = '/opt/emuvista-agent'
CONFIG = '/etc/emuvista-agent/config.json'
DATA = '/var/lib/emuvista-agent/state'
LOG = str(Path(DATA).with_name('agent.log'))
ENV_FILE = '/run/emuvista-agent.env'

DSH_VERSION = '0.2.3-alpha.4'
DSH_INSTALL_COMMAND = (
    'npm install --global '
    '--allow-scripts=@deepseek-ai/dsh-subprocess-local,koffi,node-pty,@google/genai,protobufjs '
    f'@deepseek-ai/dsh-sdk-client@{DSH_VERSION}'
)
DSH_PROFILE = SystemProfile('emuvista-dsh', subset=BaseSystem.DEFAULT)
DSH_DOCKER_IMAGES = {
    platform: {DSH_PROFILE: DockerImage('node:24.22.3-bookworm-slim', [])}
    for platform in Platform
}
