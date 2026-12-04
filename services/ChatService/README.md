# ChatService

ChatService is a composite service for SEED Emulator. It deploys a Tinode chat environment on ordinary SEED nodes using two logical roles:

- `ChatServer` runs MySQL and the Tinode daemon, and serves the HTTP and gRPC API that clients connect to.
- `ChatClient` runs `tn-cli` and connects an interactive command-line client to a `ChatServer`.

`ChatService` coordinates role relationships, node placement, credentials, and ports. It generates containers through the SEED `Node` API and does not require a dedicated application image.

## Basic usage

```python
from seedemu.core import Binding, Filter
from services.ChatService import ChatService

chat = ChatService(tncli_pkg="packages/tn-cli.tar.gz")

chat.installServer("chat151")
emulator.addBinding(
    Binding("chat151", filter=Filter(asn=151, nodeName="host_0"))
)

for vnode in ("cli152", "cli153"):
    chat.installClient(vnode, server_vnode="chat151")

emulator.addLayer(chat)
```

Each client vnode needs its own binding. A client may reference a server inside the topology with `server_vnode`, or a server outside it with `server_addr`; exactly one of the two is required.

## Server address resolution

A `ChatClient` created with `server_vnode` does not carry an address at build time. During `configure()`, `ChatService` looks up the resolved binding of the server vnode, takes that node's primary local-network address, and sets it on every client that references it. Clients attached with `server_addr` keep the supplied address.

The default ports are HTTP `6060` and gRPC `16060`. Change them on the service with `setHttpPort()` and `setGrpcPort()`; clients inherit the service ports during `configure()`.

## Credentials

The development defaults describe a lab deployment only: database user `tinode`, database password `tinode123`, database name `tinode`. Override them before deploying anywhere else:

```python
chat.setDbUser("...")
chat.setDbPassword("...")
chat.setDbName("...")
```

Clients use the upstream sample API key defined in `ChatServer.py`. Each Agent authenticates with its own configured chat account.

Values interpolated into generated shell and `sed` expressions pass through `check_safe()`, which accepts only alphanumerics and `_ - . @`, so a credential cannot break out of the generated commands.

## Examples

- [H16 chat service](../../examples/H16_chat_service/README.md) provisions Alice and Bob and checks a two-way conversation.
- [H17 chat agents](../../examples/H17_chat_agent/README.md) runs five LangChain residents with a chat dashboard.

## Chat packages

H16 and H17 download Tinode during the server image build. The version and expected SHA-256 are pinned in `ChatServer.py`. To supply an archive explicitly, pass its path as `tinode_pkg`. The optional interactive CLI role takes its own archive through `tncli_pkg`.

## Security boundaries

- The database user, password, and name are validated before interpolation into generated `mysql` and `sed` commands.
- Clients receive the server address resolved from the emulated local network, not from a hostname that the surrounding environment controls.
- Database and Tinode API credentials in this repository are lab defaults. Replace them, and keep the deployment off untrusted networks, before using it for anything sensitive.

## Main configuration API

```text
ChatService
  installServer(vnode)
  installClient(vnode, server_vnode=None, server_addr=None)
  setTinodePackage(path)
  setTnCliPackage(path)
  setTinodeGrpcVersion(version)
  setDbUser(user)
  setDbPassword(password)
  setDbName(name)
  setHttpPort(port)
  setGrpcPort(port)

ChatServer
  install(node)

ChatClient
  install(node)
  setServerVnode(vnode)
  setServerAddr(addr)
  setServerPorts(http_port, grpc_port)
```

## Default server deployment and AgentService

`ChatService()` can deploy a server without a local archive. Image construction
downloads Tinode 0.25.5 for Linux AMD64 and checks its pinned SHA256. Supplying a
local server archive remains supported; CLI clients still need their own archive.
`setHostname(name)` supplies the internal DNS name for Agent connections.
`getAgentTools()` exports the [chat tool package](tools/README.md), including group membership, read receipts and paginated history. Personal credentials belong in `persona.accounts.chat` as `username`,
`password` and `name`. Tools authenticate locally through WebSocket requests.
An explicit server `setSavePath(path)` preserves MySQL chat data across compilation.
