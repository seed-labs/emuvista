# Six-system handover for GD-2610-085

This optional operator check runs against an existing **legacy** company. It ties
an original settlement case to a supplemental review without reopening the
original ticket. No live receipts or machine-specific application IDs are included.

## Baseline and preconditions

Follow the [operator guide](../docs/operations.md) before running these commands.
Use the [snapshot](../../initial_data/README.md) or the same legacy export used to
populate the lab. Prepare the separate `CZ0021` employee handbook, observer links
and read-only share. The handover also reads the **private** incident created by a
seeded `v0 G4` trial without `--employee`. Close that trial before publication.
Keep the deployed copies of `archive.py` and `desk_routes.py` available in the
controller's public mount for comparison with the current source.
An existing legacy attachment keeps the supplement bound to its original
`H98-duty-*` review. Otherwise the handover uses the `ops-rc-*` review in
**值班交接记录** and stores its `ops-handover-*` note in **值班复核归档**.

Stop unrelated maintenance, imports and snapshot restores first. The controller
lock serializes work within this package only. It cannot coordinate external
processes or make writes to different applications atomic.

| System | Evidence required |
| --- | --- |
| ERPNext | Order `DD2610070127` for `SH0060` (竹影鲜果屋), CNY 48.08 at 11:21:19 on October 7, 2026 in UTC+08. |
| OpenProject | Closed settlement work package with the original author, assignee, schedule, description and closure journal. |
| GLPI | Original `GD-2610-085` opened October 8 and closed October 9. The review ticket must have a different native ID. |
| BookStack | Historical `KB-025`, employee handbook and review SOP with matching paths and source facts. |
| Nextcloud | The ticket index and October order ledger under `CZ0001`'s `商户经营与对账` folder, the department's read-only share and the private review index. |
| Zulip | The original `支付与对账` thread in chronological order and a separate private operations channel. |

[linked_sources.py](linked_sources.py) uses the native ERPNext and OpenProject
runtimes for readback. [catalog.inc](catalog.inc) retrieves just the matching
CSV rows. The business day comes from the order, one day before the ticket opened.

## Operator workflow

From [deception_chain/](../), inspect the original records and discover any
missing supplements with

```sh
python3 -B handover/handover.py plan
```

`plan` still requires a valid baseline and access to all six systems.
`verify` is the default action and requires the complete supplement.
Only the explicit `python3 -B handover/handover.py publish` command creates
records. It adds a [BookStack page](book.inc) with three checked links, a
[GLPI follow-up](followup.inc) on the review, a private drive note and two
messages in the private topic. The original order, work package and historical
ticket remain unchanged. The publisher reads the supplement back and checks
the original delivery again.

```sh
python3 -B handover/handover.py verify
```

Existing conflicting content stops publication. After interruption, inspect
`plan` before retrying. Matching records can be reused. All actions print a
JSON receipt. The optional `--out FILE` writes to a new file only. Use a private
directory outside the checkout. The receipt proves consistency of the checked
records at readback time. It makes no claim about independent discovery.
