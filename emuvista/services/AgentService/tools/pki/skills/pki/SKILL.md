---
name: pki
description: Inspect certificates and diagnose TLS from this device.
---

- Run `scripts/pki.py list` to see the available operations.
- Run `scripts/pki.py COMMAND --schema` to see an operation's arguments.
- Run `scripts/pki.py COMMAND --args -` and pass the JSON arguments through stdin.

Operations use the current device's certificate store and execution environment.
