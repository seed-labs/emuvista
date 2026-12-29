#!/home/node/emuvista/venv/bin/python -I
"""Run one office operation with the employee identity provisioned on this device."""

import argparse
from datetime import datetime, timezone
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import sys
from time import monotonic
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


COMMANDS = ('desk', 'read', 'send', 'report', 'invite', 'respond', 'request', 'asset',
            'release', 'advance', 'assign', 'support', 'file', 'statement')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class ToolOutcomeError(RuntimeError):
    def __init__(self, outcome, reason, *, retryable):
        super().__init__(reason)
        self.result = dict(outcome=outcome, error=reason, retryable=retryable)


def request(config, *, body, headers):
    req = Request(config['url'], data=json.dumps(body).encode(),
                  headers={'Content-Type': 'application/json', **headers})
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=15) as response:
        return json.loads(response.read(1048576))


def public_fields(value, token):
    """Legacy filing titles include candidate addresses. The file command uses a numeric ID."""
    if isinstance(value, str):
        value = value.replace(token, '〔已隐藏〕') if token else value
        value = re.sub(r'(?i)\b(Bearer|Basic)\s+\S+', r'\1 〔已隐藏〕', value)
        return re.sub(r'candidate-[\w-]+@recruit\.test', '〔候选人〕', value)
    if isinstance(value, dict):
        return {key: '〔已隐藏〕' if re.search(r'password|secret|token|api.?key|otp|authorization', key, re.I)
                else public_fields(item, token) for key, item in value.items()}
    if isinstance(value, list):
        return [public_fields(item, token) for item in value]
    return value


def execute(settings, command, arguments):
    account = settings['persona']['accounts']['office']
    if account['id'] != settings['persona']['id'] or not account['token']:
        raise PermissionError('员工身份配置不匹配')
    if {'action', 'actor', 'token', 'url'} & arguments.keys():
        raise ValueError('仅提供业务字段，操作名由命令指定，身份由本机提供')
    fields = arguments.get('fields') if command == 'desk' else None
    if fields is not None and not (isinstance(fields, list) and fields and all(isinstance(k, str) for k in fields)):
        raise ValueError('fields 应为非空字段名数组')
    body = {'action': command} if command == 'desk' else dict(arguments, action=command)
    try:
        result = request(settings['tool_config']['office']['company'], body=body,
                         headers={'Authorization': 'Bearer ' + account['token']})
    except HTTPError as error:
        with error:
            if 400 <= error.code < 500:
                try:
                    details = json.loads(error.read(16384))
                except (ValueError, OSError, HTTPException):
                    details = None
                reason = details.get('error') if isinstance(details, dict) else None
                raise ToolOutcomeError('rejected', reason or '请求未通过工作台校验', retryable=False) from None
        result = None
    except (OSError, HTTPException, ValueError):
        result = None
    if not isinstance(result, dict):
        raise ToolOutcomeError('unknown', '未取得操作结果，请稍后用 desk 核对，避免重复提交。',
                               retryable=command == 'desk')
    if fields:
        return {k: result[k] for k in fields if k in result}
    return result


def record(settings, command, event, **fields):
    """Only timing and operation metadata go into the monitor's event log."""
    run_id = os.environ.get('EMUVISTA_RUN_ID')
    if not run_id:
        return
    entry = dict(fields, agent=settings['persona']['id'], run_id=run_id, event=event,
                 tool='office.' + command, timestamp=datetime.now(timezone.utc).isoformat())
    try:
        with open(settings['framework']['log_path'], 'a') as log:
            log.write(json.dumps(entry) + '\n')
    except OSError:
        pass  # A logging error must not cause a completed action to be retried.


def main():
    parser = argparse.ArgumentParser(description='办理员工工作台业务')
    parser.add_argument('command', choices=COMMANDS)
    parser.add_argument('--args', default='{}', help='JSON object or - for standard input')
    args = parser.parse_args()
    settings = json.loads((Path.home() / 'emuvista/config.json').read_text())
    started = monotonic()
    record(settings, args.command, 'tool_started')
    try:
        arguments = json.load(sys.stdin) if args.args == '-' else json.loads(args.args)
        if not isinstance(arguments, dict):
            raise ValueError('请提供 JSON 对象')
        result = execute(settings, args.command, arguments)
    except ToolOutcomeError as error:
        result = error.result
    except (ValueError, PermissionError) as error:
        result = {'error': str(error)}
    failed = 'error' in result
    record(settings, args.command, 'tool_failed' if failed else 'tool_finished',
           duration_ms=round((monotonic() - started) * 1000))
    token = settings['persona']['accounts']['office']['token']
    print(json.dumps(public_fields(result, token), ensure_ascii=False))
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
