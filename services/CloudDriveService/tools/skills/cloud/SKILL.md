---
name: cloud
description: Upload, download, and share files using your cloud drive.
---

Run `scripts/cloud.py COMMAND --args -`. Pass your cloud drive `username` and
`password` through stdin for file operations. Use `service_id` from `storage_find`
to select a service by name.

- `storage_find` lists the drives available in the world.
- `file_upload` takes a file `path` and either `text` or `content_base64`. The parent
  folder must exist.
- `file_download` takes a file `path` and returns Base64 data.
- `file_share` takes `path` and the recipient's cloud `recipient` username. Sharing is read-only.

Paths are absolute within your drive, for example `/notes.txt`.
