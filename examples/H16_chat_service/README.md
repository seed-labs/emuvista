# H16 Chat Service

This example deploys Tinode and MySQL on the shared H00 mini Internet. The chat host in AS150 serves `chat.com:6060` inside the emulation and publishes port `16061` on host loopback. ChatService provisions Alice and Bob from `accounts.json` at startup.

## Build and start

Run these commands from the example directory using the project's SEED Emulator Python environment and Docker Compose v2. The conversation check reaches the chat server through the published port, so only the chat host needs to run.

```sh
export COMPOSE_PROJECT_NAME=emuvista-h16
python3 -m pip install -r requirements.txt
python3 chat_service.py
cd output
docker compose build ad739b7b201eccafa592110d2bf214a7
docker compose build hnode_150_chat
docker compose up -d --no-deps --wait hnode_150_chat
cd ..
```

## Check the conversation

```sh
python3 chat_service.py --check
```

The host-side check invokes the Agent tool registry as two residents. Alice finds Bob and sends a uniquely tagged message. Bob finds it in his inbox and replies to the sender. The check verifies Alice receives the reply and Bob's second inbox read excludes the original message. Success prints `PASS: Alice and Bob exchanged messages using their provisioned accounts.`

Use the same `--port` for compilation and checking when overriding the host port. Use a fresh `--output` directory to recompile. Bring down the deployment before running H17 to release the shared H00 subnets:

```sh
docker compose -p emuvista-h16 -f output/docker-compose.yml down
```
