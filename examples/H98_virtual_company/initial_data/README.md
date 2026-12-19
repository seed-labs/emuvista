# Legacy H98 initial data

This directory contains a fixed history for the fictional company 杭州澄栈数智服务有限公司
(CZ), from 2026-09-12 through 2026-12-11 in Asia/Shanghai. The H98 startup
scripts do not load it. Keep the current demo configuration unchanged.

这批数据可单独查看和校验。先从[工单与订单索引](collaboration/files/01%20工单与订单索引.csv)
选一张工单，用订单号查当月流水，用工单号查相关消息、复核任务和知识库纪要。
数据包不包含登录凭据，启动 H98 时不会自动导入。

## Check the snapshot

From the repository root, run the following command with Python 3.10 or newer.
It uses the standard library and reads only the snapshot.

```sh
python3 examples/H98_virtual_company/initial_data/validate.py
```

[manifest.json](manifest.json) lists SHA-256 digests and record counts for the
10 JSON tables and 10 shared files. The check also follows references between
tables and compares the monthly order ledgers and merchant totals with the JSON.

## Follow one case

Ticket `GD-2609-001` refers to order `DD2609120154` at shop `SH0038` (望江食集).
The order was placed on September 12 and the ticket was opened the next day.
Search the ticket ID in the messages and review tasks, then read knowledge
entry `KB-001`. Only some tickets have a task or a knowledge entry.

## Tables

Each JSON file contains one UTF-8 array. Keep IDs as strings and preserve the
order of the three project names.

| Path | Records | How to interpret the records |
| --- | ---: | --- |
| [organization/departments.json](organization/departments.json) | 8 | Department names used by employees |
| [organization/employees.json](organization/employees.json) | 40 | Employee `id`, department and manager (`reportsTo`, null at the root) |
| [business/merchants.json](business/merchants.json) | 100 | Merchant `id`, name, city and category |
| [business/orders.json](business/orders.json) | 34,629 | `shop` references a merchant. `customer` is one of 5,000 aliases. `cents` is an integer in fen. |
| [business/expenses.json](business/expenses.json) | 150 | `author` and `approver` reference employees. `amount` is in yuan. |
| [collaboration/tickets.json](collaboration/tickets.json) | 300 | `key` identifies the ticket. `order` references an order. A null `closed` means open. |
| [collaboration/messages.json](collaboration/messages.json) | 5,000 | Messages carry `ticket`, `order` or `expense` only when the text quotes that ID. |
| [collaboration/projects.json](collaboration/projects.json) | 3 | Project names in legacy index order |
| [collaboration/tasks.json](collaboration/tasks.json) | 150 | `project` is a zero-based index into the project names. `ticket` links to the source ticket. |
| [collaboration/knowledge.json](collaboration/knowledge.json) | 80 | `key` identifies a page and `ticket` links to the resolved case. |

For an importer, load the departments, employees, merchants and projects first.
Use the original employee IDs to resolve reporting lines, authors and assignees.
Then load orders, expenses and tickets before the records that refer to them.
Keep the CZ identifiers separate from the default demo identities.

[Shared files](collaboration/files/) contain a reconciliation guide, the
ticket index and four pairs of monthly ledgers and merchant summaries. The CSVs
are UTF-8 with a BOM. They present the same orders as the JSON table. Count
each order only once and use its local order date to select the ledger.

See [data sources and transformations](SOURCES.md) for attribution, units and
the limits of the simulation.
