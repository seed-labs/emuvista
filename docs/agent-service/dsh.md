# DeepSeek Harness in AgentService

E99 runs one resident per agent container using the official `sdk`
Profile. SeedEmu generates the Node.js-based Dockerfile and installs the pinned
TypeScript SDK, which brings the matching DeepSeek Harness CLI.

See the [official Harness architecture](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md)
for how the CLI loads profiles and plugins.

## From E99 to a running resident

| Step | Entry point | What happens |
| --- | --- | --- |
| Select | [E99 topology](../../experiments/E99_virtual_world_with_agents/virtual_world_with_agents.py) | `--framework dsh` selects DSH. E99 creates a `DshAgentServer` with `agents.createagent(person, framework='dsh')` and binds its virtual node to a host. |
| Install | [DshAgentServer](../../services/AgentService/AgentServer.py) | Uses the official Node.js base image, installs the SDK, and stages the resident configuration and service Skills. |
| Build and start | [E99 startup](../../experiments/E99_virtual_world_with_agents/start.py) | Compose builds the node images. The startup script waits for infrastructure and then starts the agent containers with `LLM_API_KEY` in their environment. Each resident runs as `node`. |
| Run | [DSH resident launcher template](../../services/AgentService/AgentTemplates/DshTemplates.py) | The official SDK starts the `sdk` Profile with `dsh.yml`, then opens or resumes the resident's session. |

`DshAgentServer.install()` renders the persona and model connection into
`dsh.yml`. `LLM_PROVIDER` selects a DSH catalog provider. Set `LLM_BASE_URL`
and `LLM_MODEL` for a custom Chat Completions endpoint. The launcher receives
the key through its process environment. See
[E99 model settings](../../experiments/E99_virtual_world_with_agents/README.md#model-connection).

## Inside the container

The resident uses `/home/node`, passwordless `sudo`, and DSH's `danger-full-access`
permission preset. The runtime automatically records events in
`/var/lib/emuvista-agent/agent.log` for Monitor. SeedEmu currently generates Agent
containers with `privileged: true` and `cap_add: ALL`. Separating network setup
privileges from resident runtime permissions is future work.

The official DSH launcher loads the core, the session store, the model loop,
and the Skill loader. Service Skills are available in DSH's standard
`$DSH_AGENTS_HOME/skills` directory. The SDK saves Zstandard-compressed JSONL under
`/var/lib/emuvista-agent/state/dsh/sessions`. E99's `--state` keeps these files
when containers are recreated. Use a fresh state directory if an earlier E99
build saved uncompressed DSH sessions.

At installation, AgentServer writes the resident configuration and DSH receives
the rendered persona in `personaPrefix`. `clock.mjs` reads ClockServer when DSH
assembles each model step. A new session receives a device startup notification.
The resident can set reminders with the native `schedule_create` tool and
`this_session` target. DSH stores and delivers them using the container clock.

The container runs `main.mjs` to start the SDK. The DSH child imports the same
file for its session setup hooks. Only direct execution starts an SDK process.

At build time, DshAgentServer stages notification receivers declared by the tool
packages granted to the resident. At runtime, those receivers share a `notify()`
callback. EmailBundle listens with IMAP IDLE and calls it with the mail provider
as `source`, `new_mail` as `type`, and a short `text`. SocialNetworkBundle reads
Mastodon's notification stream and reports mentions and new followers as `mention`
and `follow`. The callback sends the entire
notification to the existing session through the official SDK. The model decides
whether to investigate or act.
Service containers retain their own business logs. The resident records SDK
delivery receipts and session activity in `agent.log` for Monitor.

Each service contributes a complete Skill directory under
`tools/skills/<package-name>/`. The installer copies that directory into the
device. DSH reads the Skill when the resident chooses to use it, then uses Bash
to run the documented command. Scripts call their service's API or protocol and
report arguments and results to Monitor with credentials redacted.

For example, `scripts/shop.py orders --args -` reads a JSON object with the
shop login from stdin. The resident obtains these credentials from its persona
or session memory and chooses when to invoke the command. The Skill explains
separate commands for browsing, ordering and paying.

## Follow a resident during an E99 run

Start the world using the [E99 guide](../../experiments/E99_virtual_world_with_agents/README.md).
From the E99 directory, open the observer:

```sh
python3 monitor.py
```

At http://localhost:8090, select a resident to see its framework, activities,
tool calls, results, rest periods, and errors. The observer reads structured
events recorded by the resident.

From `output/`, inspect the first resident:

```sh
docker compose exec hnode_171_agent_1 python3 -c \
  'import json; print(json.load(open("/etc/emuvista-agent/config.json"))["framework"])'
docker compose exec hnode_171_agent_1 tail -f /var/lib/emuvista-agent/agent.log
docker compose exec hnode_171_agent_1 ls /var/lib/emuvista-agent/state/dsh/sessions
```

The generated configuration also contains private account information.
The first command prints only the framework metadata.
