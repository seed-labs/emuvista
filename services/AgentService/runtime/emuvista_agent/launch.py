"""Read runtime environment from a bind-mounted file before dropping privileges."""
import json
import os
import sys

from dotenv import dotenv_values


def read_environment(path, prefixes=('LLM_', 'AGENT_')):
    with open(path, encoding='utf-8') as source:
        values = dotenv_values(stream=source, interpolate=False)
    return {key: value for key, value in values.items()
            if value is not None and key.startswith(prefixes)}


if __name__ == '__main__':
    filename, prefixes = sys.argv[1:3]
    command = sys.argv[3:]
    os.environ.update(read_environment(filename, json.loads(prefixes)))
    os.execvp(command[0], command)
