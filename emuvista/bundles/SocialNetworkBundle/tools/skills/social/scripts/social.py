#!/opt/emuvista-agent/venv/bin/python -I
"""Use the social network account that this device is signed in to."""

from emuvista_agent.observation import Observation, command_arguments, device_settings
from emuvista_tools_social.client import COMMANDS, session_for


def main():
    operation, arguments = command_arguments('Use your social network account.', COMMANDS)
    settings = device_settings()
    observation = Observation(settings, 'social.' + operation, arguments)
    try:
        session = session_for(settings['tool_config'].get('social', {}),
                              settings['persona'].get('accounts', {}).get('social'), arguments.get('instance'))
        result = COMMANDS[operation](session, arguments)
    except Exception as error:
        return observation.failure(error)
    return observation.success(result)


if __name__ == '__main__':
    raise SystemExit(main())
