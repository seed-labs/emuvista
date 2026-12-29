"""Agent deployment paths and the pinned DSH system profile."""

from seedemu.compiler import DockerImage, Platform
from seedemu.core import BaseSystem, SystemProfile

HOME = '/home/node'
ROOT = HOME + '/emuvista'
CONFIG = ROOT + '/config.json'
ENV_FILE = HOME + '/.env'
DATA = ROOT + '/state'
LOG = ROOT + '/agent.log'

DSH_VERSION = '0.2.3-alpha.4'
DSH_INSTALL_COMMAND = (
    f'cd {ROOT} && '
    'echo "allow-scripts=@deepseek-ai/dsh-subprocess-local,koffi,node-pty,@google/genai,protobufjs,node-calls-python" > .npmrc && '
    'npm_package_config_node_gyp_nodedir=/usr/local npm install --save-exact '
    'node-calls-python@1.13.0 '
    f'@deepseek-ai/dsh-sdk-client@{DSH_VERSION}'
)
DSH_PROFILE = SystemProfile('emuvista-dsh', subset=BaseSystem.DEFAULT)
DSH_DOCKER_IMAGES = {
    platform: {DSH_PROFILE: DockerImage('node:24.22.3-bookworm-slim', [])}
    for platform in Platform
}
