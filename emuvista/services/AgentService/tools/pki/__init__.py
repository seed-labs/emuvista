"""PKI-domain tools."""

from .skill.scripts.registration import register_pki_tools
from .skill.scripts.tools import PKITools

__all__ = ["PKITools", "register_pki_tools", "getAgentTools"]


def getAgentTools():
    from pathlib import Path
    from ...AgentApp import AgentApp

    return AgentApp('pki', Path(__file__).parent, tools='.', requirements=('pydantic>=2,<3',),
                    software=('openssl', 'coreutils'))
