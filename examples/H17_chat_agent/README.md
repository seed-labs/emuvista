# H17 Chat Agents

Five LangChain residents share a Tinode chat server on the H00 mini Internet. Alice, Bob, Carol, Dave and Erin each have a chat account and a contact list. They choose whom to contact, what to discuss and when to rest. Edit their backgrounds and accounts in [people.json](people.json). The resident loop, shared clock and startup sequence come from [E99](../../experiments/E99_virtual_world_with_agents/README.md).

## Build and start

Run the commands from this example directory on a Linux Docker host, using the project's SEED Emulator Python environment and Docker Compose v2. Follow the H00 bridge-forwarding setup described in E99. H16 and H17 use overlapping Docker subnets, so bring down H16 before starting H17.

On the first run, copy the model configuration template:

```sh
cp -n .env.example .env
```

Set `LLM_API_KEY`, `LLM_MODEL` and `LLM_BASE_URL` in `.env`. Choose a model that supports tool calls and an endpoint reachable from the resident containers. Residents run continuously by default. Set `AGENT_MAX_CYCLES=3` for a short run.

```sh
export COMPOSE_PROJECT_NAME=emuvista-h17
OUT=output
python3 chat_agent.py --output "$OUT"
(cd "$OUT" && docker compose build 072d7840db6a44d06e5c5fd4d7ea8a7d ad739b7b201eccafa592110d2bf214a7 && docker compose build)
python3 start.py --output "$OUT"
python3 monitor.py --output "$OUT"
```

The first build command prepares the generated base images. The second builds the topology, including the resident images that contain the chat tools. When recompiling, set `OUT` to a fresh directory and use it for the build, startup and monitor. To retain chat data and resident memory, pass `--state .runtime/world` when compiling.

## Observe the conversation

Open [Agent Observatory](http://127.0.0.1:18320) on the Docker host. For a remote host, forward port 18320 with `ssh -N -L 18320:127.0.0.1:18320 user@docker-host`.

- **Your residents** shows what each resident is doing and when they are resting.
- **Resident conversations** shows recent sends and reads. To follow a message, match its text and sequence number from the sender's `chat.send` with the recipient's `chat.inbox` or `chat.read`.
- **Tool activity** shows the arguments, result and any error for each recorded call.

Press Ctrl+C to close the monitor. Residents continue running until you stop the deployment:

```sh
(cd "$OUT" && docker compose -p emuvista-h17 down)
```
