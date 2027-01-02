# Legacy H98 initial data

This directory contains a fixed history for the fictional company 杭州澄栈数智服务有限公司
(CZ), from 2026-09-12 through 2026-12-11 in Asia/Shanghai. The [standard H98
build and startup](../README.md#start) load this snapshot automatically.

启动后，可从员工门户的“历史订单查询”用工单号查订单，再到工单、聊天、项目和知识库核对记录。
对账文件可在员工网盘的“支付宝业务对账”目录查看，也可离线查阅[工单与订单索引](collaboration/files/01%20工单与订单索引.csv)。旧部署沿用原共享目录。
历史员工编号用于标记业务归属，登录仍使用现有员工账号。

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

[Shared files](collaboration/files/) contain a reconciliation guide, the
ticket index and four pairs of monthly ledgers and merchant summaries. The CSVs
are UTF-8 with a BOM. They present the same orders as the JSON table. Count
each order only once and use its local order date to select the ledger.

See [data sources and transformations](SOURCES.md) for attribution, units and
the limits of the simulation.
