"""Templates and deployment constants for agent containers."""

from .AgentConstants import (
    CONFIG, DATA, DSH_DOCKER_IMAGES, DSH_INSTALL_COMMAND, DSH_PROFILE, ENV_FILE, HOME, LOG, ROOT,
)
from .DshTemplates import DSH_RESIDENT_INSTRUCTIONS, DshAgentFileTemplates
from .PersonaTemplates import build_system_prompt
