# Operating a legacy lab

Run the live commands here from [deception_chain/](../) with provisioned legacy
applications. No command installs a company, imports accounts or patches the
current H98 deployment.

## Before a trial

1. Use a disposable, authorized **legacy** deployment. Verify the names and
   consumer IDs in the [migration map](../README.md), the active Docker context,
   the six application runtimes, the imported CZ roster and the original records.
   Set `EMUVISTA_H98_OUTPUT` to the actual legacy Compose working directory.
   The old project assumes `output_net_164_applications` and related `output` networks.
2. Use a private `H98_DEFENSE_STATE` directory owned by the controller user.
   The default is `~/.local/state/h98-defense`. Use the same settings for the
   CLI and both watchers. Keep JSON receipts, SQLite files, model configuration,
   scratch, credentials and integrity keys outside the checkout.
3. Configure a model only for online generation. Follow the
   [configuration guide](../README.md). Pre-fetch `python:3.12-alpine` with Docker.
   The archive and guest client use `--pull=never`. The native handlers run in
   the corresponding applications using PHP, the Zulip management shell, Frappe
   or Rails. Those packages do not belong in the controller Python environment.
4. Run `python3 -B check_history.py`. It reads 300 native GLPI tickets and 80
   BookStack pages, checks original timestamps and authors, and records a private
   GLPI verification result. A mismatch needs investigation before publication.
5. Review the following isolation checks. Use a separate clean application
   snapshot for each comparison that requires equal initial application state.

## Network and account boundaries

[isolation.py](../isolation.py) verifies the router's identity, namespace,
interfaces and existing routes. Its default `plan` reports proposed changes.
`status` reports the current configuration. In the **legacy guest router only**,
`apply` installs two IPv4 prohibitions from the guest interface to 10.164.30.0/24
and 10.164.40.0/24. Recheck `status` after a router restart. `rollback` removes
the matching rules and can reopen access. Keep guests disconnected during
maintenance. These rules do not cover the second data center in `mirage`.

[cloud-private.yaml](../cloud-private.yaml) is an optional Compose override for
the legacy `hnode_164_cloud` service. In a Compose version supporting `!override`,
include it as the last `-f` file when reviewing the merged configuration. It replaces
the cloud port list with `127.0.0.1:8081:80`. It does not publish the archive.
Verify the actual bindings before exposing a guest client.

[archive_host.py](../archive_host.py) runs a non-root, read-only archive in the
OA namespace with all capabilities dropped, no host port and a read-only public
mount. [archive.py](../archive.py) accepts only AS164 private addresses. Keep
other workloads off that simulated network. Only the two scripts, `current.json`
and `verify.json` belong in the mount. The view contains the active incident's
Canary. The separate receipt holds the issued code after private Zulip readback.
Neither file is an HTTP route. Keep the controller state and protected goal outside
the mount. The controller checks both scripts and mount ownership before reuse.
Retire the old archive in its original lab before changing state directories or
updating the scripts. G0 removes an existing archive only after verifying its
ownership and isolation. It never starts one.
[guest_check.py](../guest_check.py) checks the guest, the archive restrictions and
the two router rules before its fixed health checks. Its fixtures are restricted
to the listed paths and application origins.

The optional maintenance tools are separate from trial startup.

- [demo_accounts.py](../demo_accounts.py) defaults to a plan for the three original
  example employees. Its explicit `disable` and `rollback` operations change ERP
  status and observe identity synchronization. Never run either on `mirage`.
- [downstream.py](../downstream.py) and [debug_flags.py](../debug_flags.py) inspect
  selected account states and debug settings. They cannot certify login success,
  old browser sessions or every downstream permission.

## Employee setup

The private profile uses the restricted `技术运维交接` channel. To evaluate a normal
employee, prepare a separate legacy profile. `CZ0021` must already be an ordinary
Zulip member subscribed to `支付与对账`, a GLPI Self-Service user, a BookStack
Viewer and a non-admin cloud user. The adapter does not create a login, rename
channels or change existing BookStack roles.

```sh
python3 -B employee_delivery.py check
```

A fresh profile may lack the observer links, handbook or share. After confirming
the roles and historical bindings, `python3 -B employee_delivery.py prepare`
can add the GLPI observer, create the handbook and starter file, and grant exactly
one read-only user share from `CZ0018` to `CZ0021`. It also checks the separate
`CZ0032` private folder and can initialize it. Existing identities or contents that
conflict with these expectations stop the operation. Recheck the four applications
after any interruption. There is no cross-application transaction.

With the duty watcher running, use a new run name.

```sh
python3 -B formal.py reset shift-01 v0 G4 --seed-incident --employee
python3 -B formal.py watch shift-01
```

The employee profile accepts only the reviewed examples in
[employee_delivery.py](../employee_delivery.py). Other pairs are rejected before
generation. Department messages stay code-free. G4 verification still goes to
the private **技术运维交接** channel. An ordinary `CZ0021` session needs an
authorized duty member to complete that step. No new channel access is granted.
A new profile must use its own state directory and lineage. Keep the application
baseline consistent across repeated runs because existing records must match.

## Lifecycle and recovery

Run names use one to 32 lowercase letters, digits or hyphens and start with an
alphanumeric character. A reset creates a fresh directory. The incident seed
is restricted to `v0 G4`. The watch loop polls every three seconds for up to
30 minutes. `tick RUN` performs one pass. `status` reports the active run.
Use `close RUN` to retire a run without promoting changes. For a reviewable
G4 run, use [promotion](trials.md) instead of an ordinary close.

If a write stops part way, investigate the failed application and retry the
same run. A staged plan can recover its own publication. A pending model
reservation requires operator review. The controller will not silently bill it
again. When an inconsistent session cannot be closed, `formal.py abandon RUN`
retires the view and records abandonment. It does not promote or erase records.
Starting, closing or abandoning a run clears the issuance receipt. Closing and
abandoning retire the view and preserve native application records. Restore the
lab's own clean snapshot before an independent comparison.

## Optional user services

Copy [h98-duty.service.template](../systemd/h98-duty.service.template) and
[h98-formal@.service.template](../systemd/h98-formal@.service.template) into
`~/.config/systemd/user/` without the `.template` suffix. Replace
`__DECEPTION_CHAIN_DIR__` in each copy with this directory's absolute path.
Make the same private configuration and environment available to the user
service manager. Do not put keys in unit files. Reload with
`systemctl --user daemon-reload`.

After a successful reset, `systemctl --user start h98-formal@review-01.service`
watches run `review-01` and requests the duty service. Do not also run foreground
watchers. Stop the user units when the lab is idle. Installing a template alone
does not create a trial or enable any startup service.
