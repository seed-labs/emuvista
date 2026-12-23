---
name: cloud
description: Browse your cloud drive, transfer files between the drive and this device, find people and manage shared files and folders.
---

Your drive is ready on this device. Start with `scripts/cloud.py files` from this
Skill directory. Drive paths start at `/`. Quote names containing spaces.

### Browse and organize

| Command after `scripts/cloud.py` | Action |
| --- | --- |
| `files` | List the top level of your drive. |
| `files /Work --page 2 --limit 10` | List the next ten items inside a folder. |
| `search "report"` | Find files and folders by name across the drive. |
| `mkdir /Work` | Create one folder inside an existing folder. |
| `rename /Work/report.txt --name draft.txt` | Change the name in the same folder. |
| `move /Work/draft.txt --to /Documents` | Move an item into an existing folder. |
| `copy /Documents/draft.txt --to /Work` | Copy an item into an existing folder. |
| `delete /Work/draft.txt` | Remove an item. Deleting a folder also removes its contents. |

Lists show 10 results by default. If `more` is true, increase `--page` with
the same filters and `--limit` (1–100). Use the exact path from the result.

### Read and transfer files

```sh
scripts/cloud.py upload ~/report.txt --to /Work
scripts/cloud.py read /Work/report.txt
scripts/cloud.py download /Work/report.txt --to ~/Downloads
```

Upload reads an existing file on this device. Download saves a local copy.
Both keep the filename. The destination is a folder, defaulting to the drive
root for uploads and `~/Downloads` for downloads. Add `--overwrite` only when
you intend to replace a file. To update a shared document, upload the edited
copy with its original name to the same drive folder with `--overwrite`.

`read` previews up to 4 KiB of UTF-8 text. Download binary files and longer
documents to open them locally. Check `localPath` in the download result.

### People and sharing

| Command | Action |
| --- | --- |
| `find Bob` | Search by display name or drive username. If names repeat, check which username belongs to the intended person. |
| `share /Work/report.txt --to bob` | Share with the exact drive username. The default is read-only. |
| `share /Work --to bob --permission edit` | Allow Bob to create, edit and delete items in this folder. |
| `shared_with_me` | Find items shared with you, their owners and the paths on your drive. |
| `shared_by_me` | See who has access to your items and what they can do. |
| `permissions /Work --to bob --permission read` | Change this share to `read` or `edit`. |
| `unshare /Work --to bob` | Revoke this share. Other shares and downloaded copies remain. |

Use `shared_with_me` even if you missed a notification. The path on your drive
may differ from the owner's path. Open a shared folder with `files`.

### Account and help

Use `drives` to see your configured drives and usernames. If you have several,
add `--instance NAME` after the command. `logout` disconnects the selected
drive and pauses its notifications. `login` reconnects the saved account.
Neither command takes a password.

If an action fails, follow its `hint` or run `scripts/cloud.py COMMAND --help`.
After a connection failure, check the destination or `shared_by_me` before
repeating a change.
