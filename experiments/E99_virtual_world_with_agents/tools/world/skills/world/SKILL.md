---
name: world
description: Discover installed services and check their availability.
---

Run `scripts/world.py COMMAND` from this directory. Use `--args -` to supply
JSON on stdin.

- `catalog` lists installed services.
- `probe` takes the service ID in `service` and checks whether its endpoint responds.
