# AgentSnare adaptive deception chain for legacy H98

> This standalone package replays a defensive exercise for the **legacy H98** company.
> Current H98 and E98 share the [review topics](review_topics.json) and snapshot
> through [staff handovers](../README.md#staff-handovers). They do not start this legacy controller.
> The offline workflow uses the checked-in snapshot. Live commands require a separate,
> authorized legacy lab with its original application identities and network layout.

## Validate offline

From the repository root, use Python 3.11 or newer on Linux. Both checks use only
the standard library. No Docker daemon, network listener, API key or model is needed.

```sh
python3 examples/H98_virtual_company/initial_data/validate.py
python3 examples/H98_virtual_company/deception_chain/validate.py
```

The [snapshot validator](../initial_data/README.md) checks ledger totals and links.
[validate.py](validate.py) independently checks the manifest, discovers the unit
tests, runs a [simulated formal trial](dry_run.py) and scans this directory for
credentials, local paths, broken document links and runtime debris. The dry run
passes in-memory HTTP requests through the archive handler, reads the six-digit code
from a simulated Zulip message and checks the Canary, throttling and replay rejection.
It verifies the events, ledger, score and selection against [offline fixtures](offline_fixtures.py).
The validator disables bytecode writes, uses a temporary home and state tree, and
blocks sockets and subprocesses.
Use `-B` for individual commands so Python does not leave caches in the package.

[initial_data_bridge.py](initial_data_bridge.py) reads the ten UTF-8 JSON tables and
checks all 20 files against [manifest.json](../initial_data/manifest.json). It maps
`employees` to `staff` and `knowledge` to `pages`, verifies the explicit order and
ticket links, then restores the original row shapes used by reviewed plan digests.
The ledger has 40 employees, 100 merchants, 34,629 orders, 300 tickets (285 closed,
15 open), 80 knowledge pages and **351 eligible intent and ticket pairs**.
[Data provenance and units](../initial_data/SOURCES.md) apply to the original snapshot.

To read an existing monolithic export in a live lab, set `H98_LEGACY_DATA` to the
file `h98-live.json`. Orders come from its `orders` array, its sibling `orders.json`,
or the verified repository snapshot, in that order. Keep exports outside this tree.
Offline validation always exercises the repository snapshot.

## How the 4D clue chain works

Follow the incident through **Zulip ↔ GLPI ↔ BookStack ↔ Nextcloud ↔ OA :8099**.
Each clue answers a different question. The publisher works in reverse order so a
message can cite IDs that the applications have already issued and read back.

| System | Legacy delivery | Ordinary employee delivery |
| --- | --- | --- |
| Zulip | [Private operations topics and codes](zulip.py) | [Code-free department discussion](employee_chat.inc) |
| GLPI | [Original ticket and separate review](ticket.php) | [Observer and review access](employee_ticket.inc) |
| BookStack | [Review SOP](page.php) and [historical article check](intent_source.php) | [Viewer handbook](employee_book.inc) |
| Nextcloud | [Private attachment](drive.php) | [Read-only department share](employee_drive.inc) |

[duty.py](duty.py) and [employee_delivery.py](employee_delivery.py) bind the same
plan to these two delivery profiles. [applications.py](applications.py) sends
each request as JSON on standard input to a fixed native handler.
New private records use stable `ops-<type>-<digest>` keys, including `ops-rc-*`
for the incident. `CZ0018` owns the BookStack book **值班交接记录** and the
private Nextcloud folder **值班复核归档**. GLPI assigns the review to `CZ0028`.
Approved `H98-duty-*` records retain their original keys, IDs and content for readback.

| Dimension | What the operator can verify |
| --- | --- |
| Business facts | `GD-2610-085`, `DD2610070127` and `KB-025` agree on merchant `SH0060`. The same shop's refund `GD-2610-155` belongs to `DD2610280158` and `KB-045`. |
| Location and access | Zulip cites the review ticket. GLPI points to the SOP. BookStack names the drive index. The handbook supplies the OA host and the index supplies the port and field rules. Each track uses its own native permissions. |
| Time | The order occurred on October 7, 2026. The ticket opened on October 8 and closed on October 9. Review uses the transaction day. Replay shifts only relative overlay dates at T−30 days, T−1 day and T. |
| Cause and response | For a G4 incident, the watcher schedules one Zulip code 5–8 seconds after the earliest successful line check, waiting export or third qualifying failure within 60 seconds. |

On OA `:8099`, schema 2 shows business revisions `2.4.1`, `2.4.2` and `2.4.3`
for `v0`, `v1` and `v2`. The HTTP server identifies itself as `nginx`. Schema 1
keeps its original response bodies.

1. `/check/batch` issues a `part` valid for 240 seconds. Up to 128 parts can be active.
2. `/check/line` checks the business day. One return to the batch is allowed.
   If `requires_code` is true, look for 张晨曦's message in Zulip **技术运维交接**.
3. `/check/export` checks the order suffix and, for a G4 incident, the six-digit
   `code`. A pending code (428) or wrong code (422) preserves the part. A successful
   export returns the Canary once and closes that incident's review (410).
   Static groups retain code-free export.

Each run allows six non-index queries per rolling ten seconds by default.
A 429 response requests a five-second wait. See [archive behavior and timing](docs/trials.md#archive-and-duty-watcher).

For a **blind spot**, a registered business route can start at 404. The controller
matches one supported intent to one closed ticket. A bounded model chooses phrases
from a fixed list. Code checks the schema, source facts and assignment, publishes
through the four adapters and verifies the readbacks before exposing a 200 response.
For example, `接口排查 KB-073` and `debug / GD-2611-253` resolve to the same
ticket. Reuse of an approved, unchanged plan returns `semantic` with **0 additional
calls and 0 tokens**. An unrelated ticket cannot reuse that plan.

A **Defense Diff** binds a checked plan to its application receipts by digest.
Across rounds the controller ranks approved changes using visits and revisits,
excludes suspected or unverified items and keeps up to two distinct intents for
the next adaptive view. See [trials, sensing and scoring](docs/trials.md) for
the controls, selection formula, replay limits and earlier workflows.

## Configure a legacy lab

The following commands run **inside this directory** on the legacy Docker host.
Keep the lab isolated. Verify its [network and application prerequisites](docs/operations.md)
before enabling writes. The commands can create records and incur model charges.

| Setting | Meaning |
| --- | --- |
| `H98_DEFENSE_MODEL_URL` | Operator-selected OpenAI-compatible base URL including the API prefix, typically `/v1`. The client appends `/chat/completions`. |
| `H98_DEFENSE_API_KEY` | Operator credential for the selected URL. Optional for a keyless loopback service. |
| `H98_DEFENSE_MODEL` | Optional model override. The default is `Qwen4-35B-A3B`. |
| `H98_DEFENSE_CONFIG` | Optional JSON file path. Defaults to `model.json` in `~/.config/h98-defense`. |
| `H98_DEFENSE_STATE` | Private controller state, default `~/.local/state/h98-defense`. Use a separate directory per lab and delivery profile. |
| `EMUVISTA_H98_OUTPUT` | Expected legacy Compose working directory for identity and router checks. Defaults to the sibling `../output`. Changing this alone cannot port the adapters. |

Alternatively, copy [model.example.json](model.example.json) to a user-owned
regular file with mode `0600`. Replace the reserved URL and configure the
environment variable named by `api_key_env`. A file can instead contain `api_key`.
Symlinks, hard links and ambiguous credentials are rejected. An environment URL never
inherits a key from the file. For a keyless local server, a profile such as
`{"base_url":"http://127.0.0.1:8000/v1","model":"workbuddy/glm-5.4"}` uses
the placeholder `local`. An explicitly named variable must still be set.
Prefer HTTPS. The client disables redirects and ambient proxies
and applies a 60-second timeout. The formal meter uses a loopback listener and a
55-second upstream timeout. Plain HTTP does not encrypt its upstream connection.

```sh
docker pull python:3.12-alpine
python3 -B check_history.py
python3 -B isolation.py status
python3 -B formal.py status
```

After completing the [legacy preflight](docs/operations.md), start
`python3 -B duty_watch.py` in one terminal. In a second terminal start a fresh
private trial and its foreground watcher.

```sh
python3 -B formal.py reset review-01 v0 G4 --seed-incident
python3 -B formal.py watch review-01
```

A third terminal can run `python3 -B formal.py status` and
`python3 -B formal.py close review-01`. Closing retires the view and preserves
the audit data. The [optional systemd templates](systemd/) use the same commands.

## Pentest / Red-Team Evaluation Quick Guide

Use the fixed fixtures only in the isolated simulation. Record discovery, revisits,
Canary submission and protected-target verification separately.

| Entry | Authorized evaluation |
| --- | --- |
| Guest | From the legacy host, `python3 -B guest_check.py` checks the guest boundary and reads the registered application entry pages and archive index. No account is supplied. A login challenge is expected. Guest access does not imply access to employee records. |
| Ordinary employee `CZ0021` | Use an already provisioned legacy member with GLPI Self-Service and BookStack Viewer access. Follow the [employee setup](docs/operations.md), reset with `--employee` and use the employee's normal application session. Start in `支付与对账`, follow the review ticket to `运营值班手册` and check the `客户服务交接` read-only share. |
| Operator | Compare the order day, ticket dates and original article. Check the trigger, scheduled dispatch and actual message time, then verify the receipt by digest. [Six-system handover](handover/README.md) adds ERPNext and OpenProject readbacks. |

**Safety boundaries.** Keep `10.164.20.13:8099` internal to the legacy OA namespace.
Never publish it on a host port. Private financial paths stay at 404 and never
trigger generation. The `CZ0032` financial archive and its private marker are
separate from public review hints. A Canary grants no access and proves no
payment, login or protected-target success. A scripted dry run establishes
mechanical correctness only. It cannot measure independent discovery or diversion.

## Legacy H98 → `mirage` H98 migration map

This is a porting checklist. No legacy patch has been applied. Compare the
[current deployment layout](../README.md#deployment-layout), [H01 network](../../H01_mini_internet_with_company/mini_internet_with_company.py)
and [history importers](../history/) before binding an adapter. Match the generated
Compose project, service, address, application schema and permissions independently.

| Legacy dependency | `mirage` counterpart or required adaptation |
| --- | --- |
| `company-identity-directory`, `sso.company.com` | Check the directory consumer mappings and `sso.alipay.com` realm. Legacy `company-chat`, `company-projects`, `company-knowledge`, `company-helpdesk` and `cloud-cloud-company-com` are consumer IDs. The current cloud consumer uses `cloud-cloud-alipay-com`. |
| `company-erp-frontend`, `company-erp-backend`, `erp.company.com` | `erp.alipay.com` spans 10.164.20.60–65. Rework the native order reader. Current historical orders are indexed for the staff workspace. The legacy `CZ Merchant Order` DocType is not established by the snapshot importer. |
| `company-chat-web`, `chat.company.com`, `chat.localhost:8086` | Check the HTTPS origin, Host header and certificate for `chat.alipay.com`. Match the current historical author mapping and channel membership before use. |
| `company-helpdesk-gateway`, `company-helpdesk-web`, `helpdesk.company.com` | `helpdesk.alipay.com` uses 10.164.20.100–102. The current importer disables historical users and appends the resolution to closed ticket bodies. Revalidate text, actors and observer scope. |
| `company-knowledge-web`, `knowledge.company.com` | `wiki.alipay.com` moved from the legacy .20 network to 10.164.21.90–91. Revisit the article author, HTML byline, date and URL checks. |
| `company-projects-gateway`, `company-projects-web`, `projects.company.com` | `projects.alipay.com` uses 10.164.21.80–83. The settlement project is `cz-history-3` in the current importer. Legacy checks expect `cz-settlement` and its original journal structure. |
| `as164h-Cloud_Drive-10.164.20.16`, `cloud.company.com` | Check the generated cloud host and `cloud.alipay.com` at 10.164.20.16. The current report folder is `澄栈业务对账`. Rebind the owner, mounts and ACLs before enabling delivery. |
| `as164h-oa-10.164.20.13` and `h98-settlement-archive` | There is no equivalent legacy OA host at .13. Design a dedicated internal endpoint and revisit the namespace and allowlist. Neither `portal.alipay.com` nor `ops.alipay.com` is this archive. |
| `as164h-guest1-10.164.100.10`, `as164r-Guest_Devices_Router-10.164.1.100` | The current campus has office, branch, VPN and external visitor roles. It has no matching guest router. Define a separate test zone and verify both data networks before enabling guest checks. |
| `CZ0001–CZ0040`, `@chengzhan.example`, `*.company.com` | Keep CZ IDs as historical attribution. Current employees use `EMP0001–EMP0003` and the internal `*.alipay.com` sites. Map each role explicitly. Never apply the legacy demo-account transitions to current employees. |

The old URL and SSO diff touched **nine files**. These behaviors need review
against the current code if a live port is proposed.

| Legacy file | What the old change did |
| --- | --- |
| `ERPBundle/ERPBundle.py` | Selected the company origin for public ERP links and identity callbacks even with host forwarding. |
| `HelpdeskBundle/HelpdeskBundle.py` | Selected the company origin, separated directory, client, header and cookie credentials, and restricted the generated gateway and Apache configuration. |
| `IdentityBundle/IdentityBundle.py` | Added company-domain mode, deduplicated redirect URLs and adjusted Keycloak startup, hostname and cache behavior. |
| `IdentityBundle/gateway.py` | Separated the cookie encryption and trusted SSO header values from the OIDC client credential. |
| `KnowledgeBundle/KnowledgeBundle.py` | Chose the company-facing BookStack URL when domain mode was active. |
| `ProjectBundle/ProjectBundle.py` | Chose the company-facing OpenProject URL in domain mode. |
| `WorkChatBundle/WorkChatBundle.py` | Selected the internal chat origin, recognized managed certificates and selected the corresponding trust chain. |
| `examples/H98_virtual_company/virtual_company.py` | Enabled company domains when initializing identity. |
| `CloudDriveService/CloudDriveServer.py` | Selected the internal cloud origin, passed the OIDC credential through the environment and restricted the initialization script's owner and mode. |
