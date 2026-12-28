#!/opt/emuvista-agent/venv/bin/python -I
"""Run one office operation with the employee identity provisioned on this device."""

import re
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from emuvista_agent.http import ServiceHTTPError, request
from emuvista_agent.observation import Observation, command_arguments, device_settings
from emuvista_agent.outcome import ToolOutcomeError


COMMANDS = ('desk', 'read', 'send', 'report', 'invite', 'respond', 'request', 'asset',
            'release', 'advance', 'assign', 'support', 'file', 'statement')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def public_fields(value):
    """Legacy filing titles include candidate addresses. The file command uses a numeric ID."""
    if isinstance(value, str):
        return re.sub(r'candidate-[\w-]+@recruit\.test', '〔候选人〕', value)
    if isinstance(value, dict):
        return {key: public_fields(item) for key, item in value.items()}
    if isinstance(value, list):
        return [public_fields(item) for item in value]
    return value


def execute(settings, command, arguments):
    account = settings['persona']['accounts']['office']
    if account['id'] != settings['identity'] or not account['token']:
        raise PermissionError('员工身份配置不匹配')
    if {'action', 'actor', 'token', 'url'} & arguments.keys():
        raise ValueError('仅提供业务字段，操作名由命令指定，身份由本机提供')
    fields = arguments.get('fields') if command == 'desk' else None
    if fields is not None and not (isinstance(fields, list) and fields and all(isinstance(k, str) for k in fields)):
        raise ValueError('fields 应为非空字段名数组')
    body = {'action': command} if command == 'desk' else dict(arguments, action=command)
    try:
        result = request(settings['tool_config']['office']['company'], method='POST', body=body,
                         headers={'Authorization': 'Bearer ' + account['token']}, read_error=True,
                         opener=build_opener(ProxyHandler({}), NoRedirect()))
    except ServiceHTTPError as error:
        if 400 <= error.status < 500:
            reason = error.details.get('error') if isinstance(error.details, dict) else None
            raise ToolOutcomeError('rejected', reason or '请求未通过工作台校验', retryable=False) from None
        result = None
    except OSError:
        result = None
    if not isinstance(result, dict):
        raise ToolOutcomeError('unknown', '未取得操作结果，请稍后用 desk 核对，避免重复提交。',
                               retryable=command == 'desk')
    if fields:
        return {k: result[k] for k in fields if k in result}
    return result


def main():
    command, arguments = command_arguments('办理员工工作台业务', COMMANDS)
    settings = device_settings()
    observation = Observation(settings, 'office.' + command, public_fields(arguments))
    try:
        result = execute(settings, command, arguments)
    except Exception as error:
        return observation.failure(error)
    return observation.success(public_fields(result))


if __name__ == '__main__':
    raise SystemExit(main())
