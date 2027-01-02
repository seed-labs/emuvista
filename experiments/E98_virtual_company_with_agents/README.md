# E98 — Virtual company with employees

E98 builds the [H98 company](../../examples/H98_virtual_company/) with its
[historical records](../../examples/H98_virtual_company/initial_data/README.md),
then adds 18 DSH employees, scripted visitors and a read-only workforce monitor.
Run E98 directly. It includes the company network and applications.

## Start

H98 and E98 share network addresses, container names and host ports. Before
switching or recompiling, run `docker compose down` in the previous deployment's
`output/` directory. Keep separate state directories for the two deployments.

Use an OpenAI-compatible endpoint reachable from Docker. DSH uses streaming
and tool calls, and AgentSoul requests non-streaming JSON responses with
`response_format`. For a new configuration, copy [`.env.example`](.env.example)
to `.env`. Set `LLM_BASE_URL` (usually ending in `/v1`), `LLM_MODEL` and,
if required, `LLM_API_KEY` together. The compiler selects one configuration
source in this order.

1. The shell when `LLM_BASE_URL` is exported.
2. This directory's `.env` if present.
3. The existing `../E99_virtual_world_with_agents/.env`.

Keep the selected file or shell settings available when running Compose.
The model relay uses these settings. Each workstation mounts the bundled
[`staff-model.env`](staff-model.env) to reach the relay. Keep that file
unchanged when setting up a provider.
Starting the employees can incur model charges. The public assistants and
model trial page continue to use H98's local Qwen service.

From `experiments/E98_virtual_company_with_agents/`, use the project's Python
environment and Docker Compose on Linux with `gw_priority` support.

```sh
python3 virtual_company_with_agents.py
cd output
DOCKER_BUILDKIT=0 docker compose build
docker compose up -d
```

Check progress with `docker compose ps -a`. Initializers should exit with code
0. Employees start after workspace initialization and the health checks for
the clock, model relay and commerce API.

Use `docker compose stop` in `output/` to pause and `docker compose up -d` there
to resume. A new compile starts from the initial data by default. To keep
business records, DSH sessions and AgentSoul checkpoints across builds, pass the same
`--state ~/.local/share/emuvista/e98` each time. Keep state outside the output
directory. Use `--output PATH` to change that directory and `--platform amd`
or `--platform arm` to select the compiler platform.

## Monitor

In a second terminal, from `experiments/E98_virtual_company_with_agents/`, run

```sh
python3 monitor.py
```

Open [员工工作监控](http://127.0.0.1:8090/). The monitor reads Docker state,
each employee's `agent.log` and the workspace database. **DSH 事件** shows
up to 50 recent events per employee, including notifications, tool calls
and failures. **业务流水** shows recorded business operations. **员工动态**
and **事项队列** show reporting lines, assignments and unfinished work.

Use `--port` to change the listening port or `--output PATH` to select a build.
For firewall, VPN and Web events, open the [network security dashboard](../../examples/H98_virtual_company/README.md#network-security-monitoring)
from the Operations profile. To verify the live security stream for E98, run
`python3 ../../examples/H98_virtual_company/checks/check_demo.py --security-only --output output`
from this directory.

To observe an existing employee experiment compiled under H98 before the split,
leave that deployment in place and run

```sh
python3 monitor.py --output ../../examples/H98_virtual_company/output
```

## What happens during a shift

One director, four managers and thirteen staff cover operations, engineering,
payments, customer support and HR. Each employee has an independent DSH
session and inbox. The [office skill](tools/office/skills/office/SKILL.md)
lets them inspect pending work, submit changes, review requests and contact
colleagues. Scheduled office notifications run daily from 09:00–12:00 and
13:30–18:00 Beijing time. Startup events and employee reminders can also
wake a session outside these hours.

Scripted visitors browse the public website every 3–5 minutes and apply for
open jobs roughly every six hours. The `lin` and `yu` wallets alternate support
questions about every two hours. Direct wallet inquiries enter the same
support queue and take priority over scripted visits. The support lead
assigns each open inquiry to a specialist. The reply updates the original
GLPI ticket and the wallet. Existing manual assignments are respected.

The 18 employees use the same IDs and reporting lines as the historical
roster. The [staff handover view](../../examples/H98_virtual_company/README.md#staff-handovers)
links each payment review to the original order and the email sent to the
manager. Reviewing an order does not move funds. For open work, employees
receive the local model's `reviewTip` on their own desks when available.
The local assistant runs separately from the DSH model relay.

## Browse the company

Open the [website](http://127.0.0.1:8094/) or [wallet](http://127.0.0.1:8095/)
from the host. Use `output/demo-wallet.json` and `output/initial-logins.json`
from **this E98 build** for account details.

For the internal [HQ browser profile](../../examples/H98_virtual_company/README.md#browser-access),
run `python3 ../../examples/H98_virtual_company/preview.py` from this directory.
Sign in as `EMP0001` or `EMP0003` and open **员工工作台 → 团队动态**
at `http://ops.alipay.com/office#team` to see the business records.
