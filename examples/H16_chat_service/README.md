# H16 Chat Service

This example deploys Tinode and MySQL on the shared H00 mini Internet. The chat host in AS150 serves `chat.com:6060` inside the emulation and publishes port `16061` on host loopback. ChatService provisions Alice and Bob from `accounts.json` at startup.

From this directory, using the project's SEED Emulator Python environment and Docker Compose, run:

```sh
python -m pip install -r requirements.txt
python chat_service.py
docker compose -f output/docker-compose.yml build
docker compose -f output/docker-compose.yml up -d --wait
python chat_service.py --check
```

The host-side check invokes the Agent tool registry as two residents. Alice finds Bob and sends a uniquely tagged message. Bob finds it in his inbox and replies to the sender. The check verifies Alice receives the reply and Bob's second inbox read excludes the original message. Success prints `PASS: Alice and Bob exchanged messages using their provisioned accounts.`

Use the same `--port` for compilation and checking when overriding the host port. Use a fresh `--output` directory to recompile. Stop the experiment with `docker compose -f output/docker-compose.yml down`.
