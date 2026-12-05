"""Create the configured accounts against the local running Tinode server."""
import json
from pathlib import Path
import sys

from client import ChatRequestError, Connection, account_secret, ensure_account


def provision(provider, users):
    for account in users:
        client = Connection(provider)
        try:
            secret = account_secret(account)
            ensure_account(client, account['name'], secret)
        except ChatRequestError as error:
            raise RuntimeError(f"Cannot provision {account['username']!r}: {error}") from error
        finally:
            client.socket.close()


if __name__ == '__main__':
    configuration = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    provision(configuration['provider'], configuration['users'])
