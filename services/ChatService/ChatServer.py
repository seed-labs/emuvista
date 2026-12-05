from __future__ import annotations

import json
from typing import Optional
from pathlib import Path

from seedemu.core import Node, Server

CHAT_START_SCRIPT = r'''#!/bin/bash
{reset_readiness}
service mysql start

for i in $(seq 1 30); do
    mysql -e "SELECT 1" >/dev/null 2>&1 && break
    sleep 1
done

mysql -e "CREATE USER IF NOT EXISTS '{db_user}'@'localhost' IDENTIFIED BY '{db_password}';"
mysql -e "GRANT ALL PRIVILEGES ON {db_name}.* TO '{db_user}'@'localhost';"
mysql -e "FLUSH PRIVILEGES;"

# Apply this at container start too, so an old image cannot retain the
# default email-validation requirement.
sed -i -E 's/("required"[[:space:]]*:[[:space:]]*)\["auth"\]/\1[]/' /root/tinode.conf

if ! mysql -e "USE {db_name}" >/dev/null 2>&1; then
    cd /root && ./init-db -config=./tinode.conf
fi

cd /root || exit 1
{seed_accounts}
./tinode -config=./tinode.conf -listen=:{http_port} -grpc_listen=:{grpc_port} 2>&1 | tee /root/tinode.log
'''

CHAT_SEED_SCRIPT = r'''(
    for i in $(seq 1 120); do
        if curl -fsS --max-time 2 http://127.0.0.1:{port}/ >/dev/null 2>&1; then
            /usr/bin/python3 /root/chat-init/seed_accounts.py /root/chat-init/accounts.json &&
                touch /run/chat-accounts-ready
            exit $?
        fi
        sleep 1
    done
    echo "Tinode did not start in time to provision chat accounts" >&2
    exit 1
) &'''

CHAT_CONF_SED = (
    "sed -i "
    "-e 's|\"use_adapter\": \"\"|\"use_adapter\": \"mysql\"|' "
    "-e 's|\"User\": \"root\",|\"User\": \"{user}\",\\n\\t\\t\\t\\t\"Passwd\": \"{password}\",|' "
    # This emulator has no SMTP/SMS service, so allow local test accounts to
    # register without external credential validation.
    "-e 's|\"required\": \\[\"auth\"\\]|\"required\": []|' "
    "/root/tinode.conf"
)

CHAT_CLIENT_BUILD = (
    'mkdir -p /root/tn-cli && cd /root/tn-cli && tar xzf /root/tn-cli.tgz && '
    'rm -f /root/tn-cli.tgz && '
    'pip3 install --break-system-packages -r /root/tn-cli/requirements.txt'
)

CHAT_CLIENT_ENV = """\
TINODE_HOST={host}
TINODE_HTTP_PORT={http_port}
TINODE_GRPC_PORT={grpc_port}
TINODE_API_KEY={api_key}
TNCLI_DIR=/root/tn-cli
"""

DEFAULT_API_KEY = 'AQEAAAABAAD_rAp4DJh05a1HAwFT3A6K'
_SAFE_CHARS = set('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-.@')


def check_safe(value: str, what: str) -> str:
    """Reject values which could break generated shell/sed expressions."""
    bad = sorted(set(value) - _SAFE_CHARS)
    assert not bad, '{} only allows alphanumerics and _ - . @, got {!r}: {!r}'.format(
        what, bad, value)
    return value


class ChatServer(Server):
    """Concrete Tinode server (MySQL plus the Tinode daemon)."""

    def __init__(self, tinode_pkg: Optional[str], db_user: str, db_password: str,
                 db_name: str, http_port: int, grpc_port: int):
        super().__init__()
        self.__tinode_pkg = tinode_pkg
        self.__db_user = db_user
        self.__db_password = db_password
        self.__db_name = db_name
        self.__http_port = http_port
        self.__grpc_port = grpc_port
        self.__state = None
        self.__users = {}

    def getHttpPort(self) -> int:
        return self.__http_port

    def getGrpcPort(self) -> int:
        return self.__grpc_port

    def getInitialUsers(self):
        """Return the roster that can be distributed as residents' chat accounts."""
        return [dict(account) for account in self.__users.values()]

    def setInitialConfiguration(self, configuration):
        """Replace the initial users from a mapping or a JSON file."""
        if isinstance(configuration, (str, Path)):
            configuration = json.loads(Path(configuration).read_text(encoding='utf-8'))
        users = configuration.get('users', [])
        if not isinstance(users, list):
            raise ValueError('Chat configuration users must be a list')
        self.__users = self._collectUsers(users, {})
        return self

    @staticmethod
    def _collectUsers(users, existing):
        for user in users:
            username, password = user['username'], user['password']
            name = user.get('name', username)
            if (not isinstance(username, str) or not username.strip()
                    or any(c in username for c in ':\r\n')):
                raise ValueError('Invalid chat username')
            if not isinstance(password, str) or not password or not isinstance(name, str) or not name.strip():
                raise ValueError(f'Invalid chat password or display name for {username!r}')
            if username.casefold() in existing:
                raise ValueError(f'Duplicate initial chat username {username!r}')
            existing[username.casefold()] = dict(username=username, password=password, name=name)
        return existing

    def addUser(self, account):
        """Declare one resident's accounts['chat'] on this server."""
        self._collectUsers([account], self.__users)
        return self

    def setSavePath(self, path):
        self.__state = Path(path).expanduser().resolve()
        return self

    def install(self, node: Node):
        node.addSoftware('mysql-server curl ca-certificates')
        if self.__tinode_pkg:
            node.importFile(self.__tinode_pkg, '/root/tinode.tgz')
        else:
            node.addBuildCommandAtEnd(
                'curl --fail --location --retry 5 --retry-all-errors --continue-at - '
                'https://github.com/tinode/chat/releases/download/v0.25.5/'
                'tinode-mysql.linux-amd64.tar.gz -o /root/tinode.tgz && '
                "echo 'ca37952834933d083466a6a4a786de8e80614e18f6e886be518e715293bad019  /root/tinode.tgz' "
                '| sha256sum --check -')
        node.addBuildCommandAtEnd(
            'cd /root && tar xzf tinode.tgz && rm -f tinode.tgz'
        )
        node.addBuildCommandAtEnd(CHAT_CONF_SED.format(
            user=check_safe(self.__db_user, 'db_user'),
            password=check_safe(self.__db_password, 'db_password'),
        ))
        users = self.getInitialUsers()
        if users:
            source = Path(__file__).resolve().parent
            node.addSoftware('python3 python3-websocket')
            node.importFile(str(source / 'seed_accounts.py'), '/root/chat-init/seed_accounts.py')
            node.importFile(str(source / 'tools' / 'client.py'), '/root/chat-init/client.py')
            node.setFile('/root/chat-init/accounts.json', json.dumps({
                'provider': {'url': f'http://127.0.0.1:{self.__http_port}', 'apiKey': DEFAULT_API_KEY},
                'users': users,
            }))
        node.setFile('/root/chat-start.sh', CHAT_START_SCRIPT.format(
            reset_readiness='rm -f /run/chat-accounts-ready' if users else '',
            seed_accounts=CHAT_SEED_SCRIPT.format(port=self.__http_port) if users else '',
            db_user=self.__db_user,
            db_password=self.__db_password,
            db_name=check_safe(self.__db_name, 'db_name'),
            http_port=self.__http_port,
            grpc_port=self.__grpc_port,
        ))
        if self.__state:
            database = self.__state / 'database'
            database.mkdir(parents=True, exist_ok=True)
            node.addSharedFolder('/var/lib/mysql', str(database))
            node.appendStartCommand('chown mysql:mysql /var/lib/mysql && '
                                    'if [ ! -d /var/lib/mysql/mysql ]; then '
                                    'mysqld --initialize-insecure --user=mysql --datadir=/var/lib/mysql; fi')
            node.setLabel('org.emuvista.state-path', str(self.__state))
            node.setLabel('org.emuvista.state-persistent', 'true')
        node.appendStartCommand('bash /root/chat-start.sh', fork=True)
        readiness = 'test -f /run/chat-accounts-ready && ' if users else ''
        node.addDockerCommand('HEALTHCHECK --interval=5s --timeout=5s --start-period=20s --retries=120 '
                              f'CMD {readiness}curl -fsS http://127.0.0.1:{self.__http_port}/ >/dev/null || exit 1')
        node.appendClassName('ChatService')


class ChatClient(Server):
    """Concrete tn-cli client installed on a physical node."""

    def __init__(self, tncli_pkg: str, server_vnode: Optional[str] = None,
                 server_addr: Optional[str] = None,
                 http_port: Optional[int] = None,
                 grpc_port: Optional[int] = None,
                 tinode_grpc_version: Optional[str] = None):
        super().__init__()
        self.__tncli_pkg = tncli_pkg
        self.__server_vnode = server_vnode
        self.__server_addr = server_addr
        self.__http_port = http_port
        self.__grpc_port = grpc_port
        self.__tinode_grpc_version = tinode_grpc_version

    def setServerVnode(self, vnode: str) -> 'ChatClient':
        self.__server_vnode = vnode
        return self

    def getServerVnode(self) -> Optional[str]:
        return self.__server_vnode

    def setServerAddr(self, addr: str) -> 'ChatClient':
        self.__server_addr = addr
        return self

    def getServerAddr(self) -> Optional[str]:
        return self.__server_addr

    def setServerPorts(self, http_port: int, grpc_port: int) -> 'ChatClient':
        self.__http_port = http_port
        self.__grpc_port = grpc_port
        return self

    def install(self, node: Node):
        node.addSoftware('python3 python3-pip')
        node.importFile(self.__tncli_pkg, '/root/tn-cli.tgz')
        node.addBuildCommandAtEnd(CHAT_CLIENT_BUILD)
        if self.__tinode_grpc_version:
            version = check_safe(self.__tinode_grpc_version, 'tinode_grpc_version')
            node.addBuildCommandAtEnd(
                'pip3 install --break-system-packages tinode-grpc=={}'.format(version)
            )

        if self.__server_addr:
            assert self.__http_port is not None and self.__grpc_port is not None, \
                'ChatClient: server ports are not configured.'
            node.setFile('/root/chat.env', CHAT_CLIENT_ENV.format(
                host=self.__server_addr,
                http_port=self.__http_port,
                grpc_port=self.__grpc_port,
                api_key=DEFAULT_API_KEY,
            ))

        node.appendClassName('ChatClientService')


__all__ = ['ChatServer', 'ChatClient', 'check_safe']
