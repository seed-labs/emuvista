"""Read Skill invocations from DSH session records without executing shell input."""

import ast
import json
from pathlib import PurePosixPath
import re
import shlex


SKILLS = {'email', 'payment', 'bank', 'shop', 'cloud', 'social', 'chat', 'stock', 'game', 'pki', 'domain', 'office'}
FAILURE = re.compile(r'(?m)^(?:\[stderr\] )?(?:Traceback \(most recent call last\):|'
                     r'\w+(?:Error|Exception): |\S+\.py: error: |\[exit code: [1-9]\d*\])')
HEREDOC = re.compile(r"""<<-?\s*['"]?(\w+)['"]?[ \t]*\n(.*?)^\1[ \t]*$""", re.M | re.S)


def parameters(words, stdin):
    """Only expose arguments of the Skill, never the surrounding pipe or login input."""
    args = {}
    i = 0
    while i < len(words):
        name = words[i]
        i += 1
        if not name.startswith('--'):
            continue
        key, sep, value = name[2:].partition('=')
        if not sep:
            value = True
            if i < len(words) and not words[i].startswith('--'):
                value = words[i]
                i += 1
        if key == 'args':
            try:
                data = json.loads(stdin if value == '-' else value)
            except (TypeError, ValueError):
                continue
            if isinstance(data, dict):
                args.update(data)
        else:
            args[key.replace('-', '_')] = value
    return args


def python_actions(source):
    """Recognize literal Python calls without importing or running the resident's code."""
    try:
        tree = ast.parse(source)
    except (ValueError, SyntaxError, RecursionError):
        return
    strings = {}
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Constant):
            for target in statement.targets:
                if isinstance(target, ast.Name) and isinstance(statement.value.value, str):
                    strings[target.id] = statement.value.value
        if not isinstance(statement, (ast.Expr, ast.Assign)):
            continue
        for node in ast.walk(statement):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            if isinstance(node.func, ast.Name) and node.func.id == 'open' and len(node.args) >= 2:
                path, mode = node.args[:2]
                if isinstance(mode, ast.Constant) and mode.value in ('w', 'a'):
                    name = path.value if isinstance(path, ast.Constant) else strings.get(getattr(path, 'id', ''))
                    if isinstance(name, str):
                        yield ['cat', '>>' if mode.value == 'a' else '>', name]
            elif (isinstance(node.func, ast.Attribute) and node.func.attr in ('run', 'check_output', 'check_call')
                  and isinstance(node.func.value, ast.Name) and node.func.value.id == 'subprocess'
                  and isinstance(node.args[0], (ast.List, ast.Tuple))):
                yield [v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else '?'
                       for v in node.args[0].elts]


def shell_parts(command):
    """Parse a few common shell patterns. Keep dynamic values as placeholders."""

    # Preserve quoted JSON, newlines between commands and literal stdin blocks.
    def heredoc(match):
        return ' <<< ' + shlex.quote(match[2].strip()) + '\n'

    command = command.replace('\\\n', '')
    lexer = shlex.shlex(HEREDOC.sub(heredoc, command), posix=True, punctuation_chars=';&|<>\n')
    lexer.whitespace = ' \t\r'
    lexer.whitespace_split = True
    words, stdin, aliases, functions = [], None, {}, {}
    loop = None
    for token in [*lexer, ';']:
        if not re.fullmatch(r'[;&|\n]+', token):
            words.append(token)
            continue
        part, words = words, []
        data, stdin = stdin, None
        if not part:
            continue
        if part[0] in ('echo', 'printf') and token.strip() == '|':
            stdin = part[-1]
            continue
        if '<<<' in part:
            i = part.index('<<<')
            data = part[i + 1] if i + 1 < len(part) else None
            part = part[:i]
        if part[0] == 'for' and len(part) >= 4 and part[2] == 'in' and part[1].isidentifier():
            loop = part[1], part[3:]
            continue
        if part[0] == 'done':
            loop = None
            continue
        if part[0] == 'do':
            part.pop(0)
        if len(part) > 2 and part[0].endswith('()') and part[1] == '{':
            functions[part[0][:-2]] = part[2:]
            continue
        if part and part[0] in functions:
            part = [word.replace('$1', part[1] if len(part) > 1 else '?') for word in functions[part[0]]]
        while part and (re.match(r'^\w+=', part[0]) or part[0] in ('env', 'command')):
            key, _, value = part.pop(0).partition('=')
            if value.endswith('.py'):
                aliases['$' + key] = shlex.split(value)
        if not part:
            continue
        if part[0] in aliases:
            part = aliases[part[0]] + part[1:]
        if re.fullmatch(r'(?:.*/)?python[\d.]*|\$\{?\w+\}?', part[0]):
            part.pop(0)
            while part and part[0] in ('-I', '-E', '-s', '-Es', '-P', '-B', '-u'):
                part.pop(0)
            if part and part[0] in ('-c', '-'):
                source = part[1] if len(part) > 1 and part[0] == '-c' else data
                for action in python_actions(source or ''):
                    yield action, None
                continue
        if loop and 0 < len(loop[1]) <= 32:
            var, items = loop
            for item in items:
                yield [re.sub(r'\$' + re.escape(var) + r'\b', lambda _: item, w) for w in part], data
        elif part:
            yield part, data


def skill_commands(command, copies):
    directory = ''
    files = []
    actions = []
    for part, data in shell_parts(command):
        if not part:
            continue
        if part[0] == 'cd' and len(part) > 1:
            directory = part[1]
            continue
        if part[0] == 'cp' and len(part) == 3:
            # Residents sometimes copy a Skill to a scratch directory and rename it.
            src, dst = (PurePosixPath(directory) / path for path in part[1:])
            if src.parent.name == 'scripts' and src.stem in SKILLS and dst.suffix == '.py':
                copies[dst] = src
            else:
                copies.pop(dst, None)
            continue
        if part[0] in ('cat', 'printf', 'echo'):
            for op, path in zip(part, part[1:]):
                if op in ('>', '>>') and not path.startswith(('/dev/', '&')):
                    files.append({'tool': 'file.append' if op == '>>' else 'file.write',
                                  'arguments': {'path': str(PurePosixPath(directory) / path)}})
        if len(part) < 2 or not part[0].endswith('.py'):
            continue
        path = PurePosixPath(directory) / part[0]
        path = copies.get(path, path)
        name = path.stem
        action = part[1].replace('-', '_')
        if name == 'game' and part[1] == '--args':
            # Even an invalid invocation can reveal which game operation was attempted.
            action = 'command'
            part.insert(1, action)
        if name not in SKILLS or path.parent.name != 'scripts' or not re.fullmatch(r'[a-z]\w*', action):
            continue
        if name == 'bank' and path.parent.parent.name.endswith('-bank'):
            name = path.parent.parent.name
        args = parameters(part[2:], data)
        if name == 'email' and len(part) > 2 and part[2].isdigit():
            args['message'] = part[2]
        if name == 'game' and action == 'command':
            verb = str(args.get('command', '')).split(maxsplit=1)
            if verb and re.fullmatch('[a-z]+', verb[0]):
                action = verb[0]
        actions.append({'tool': name + '.' + action, 'arguments': args})
    return actions or files


def json_results(text):
    """Only align multiple results if the entire output consists of JSON and separators."""
    decoder = json.JSONDecoder()
    results = []
    while text:
        text = re.sub(r'^(?:\s|---|===)+', '', text)
        if not text:
            break
        # DSH appends a shell exit marker after a failed application's JSON.
        if re.fullmatch(r'\[exit code: [1-9]\d*\]\s*', text):
            if results and isinstance(results[-1], dict) and results[-1].get('error'):
                return results
            return []
        try:
            value, end = decoder.raw_decode(text)
        except ValueError:
            return []
        if not isinstance(value, (dict, list)):
            return []
        results.append(value)
        text = text[end:]
    return results


def outcome(call, result):
    row = dict(call, result=result)
    if isinstance(result, dict):
        if result.get('action_status') == 'denied':
            row.update(status='denied', error=str(result.get('result', 'Denied')))
        elif result.get('error') or result.get('success') is False or result.get('action_status') == 'failed':
            row.update(status='error', error=str(result.get('error') or result.get('message') or 'Operation failed'))
    if isinstance(result, str):
        failure = FAILURE.search(result)
        if failure:
            row.update(status='error', error=result[failure.start():].splitlines()[0])
    if row['status'] == 'error' and not row.get('error'):
        row['error'] = str(result)
    return row


def display_calls(call, copies=None):
    try:
        args = json.loads(call['arguments'])
    except (TypeError, ValueError):
        args = {}
    raw = call['result']
    native = dict(call, arguments=args)
    if call['tool'] != 'bash' or not isinstance(args, dict) or not isinstance(args.get('command'), str):
        return [outcome(native, raw)]
    try:
        known = dict(copies or {})
        operations = skill_commands(args['command'], known)
        if copies is not None and call['status'] == 'success':
            copies.clear()
            copies.update(known)
    except (ValueError, RecursionError):
        operations = []
    if not operations:
        return [outcome(native, raw)]

    results = json_results(raw)
    if len(operations) == 1:
        result = results[0] if len(results) == 1 else raw
        return [outcome({**call, **operations[0]}, result)]
    if len(results) == len(operations) and (call['status'] == 'success' or
            isinstance(results[-1], dict) and results[-1].get('error')):
        return [outcome({**call, **op, 'status': 'success', 'call_id': f"{call['call_id']}:{i}",
                         'parent_call_id': call['call_id'], 'duration_ms': None,
                         'batch_duration_ms': call.get('duration_ms')}, result)
                for i, (op, result) in enumerate(zip(operations, results), 1)]

    # Short-circuiting and piped output can hide which commands actually ran.
    group = dict(call, tool='group', operations=operations, arguments={})
    if group['status'] == 'success':
        group['status'] = 'unknown'
    return [outcome(group, raw)]


class SkillReceipts:
    """Translate DSH results for one resident. Keep one event ID per shell invocation."""

    def __init__(self):
        self.copies = {}

    def observations(self, calls):
        events = []
        for call in calls:
            records = []
            for row in display_calls(call, self.copies):
                name = row['tool']
                if name == 'bash' or name.startswith('file.'):
                    continue
                if name == 'group':
                    # Shared output cannot confirm which commands were reached.
                    records.append({'tool': 'batch', 'result': {
                        'status': 'unknown', 'tools': [op['tool'] for op in row['operations']],
                        'output': row['result'],
                    }})
                    continue
                records.append({'source': name.split('.')[0], 'person': 'self',
                                'origin': 'previous_actions', 'content': '尝试执行 ' + name})
                records.append({'tool': name, 'result': {
                    'status': row['status'], 'output': row['result'],
                }})
            if records:
                events.append({'source': 'tool', 'id': call['call_id'], 'records': records})
        return events
