---
name: email
description: Use your mailbox to browse, search, read, send and reply to mail, or look up contacts.
---

Run `scripts/email.py` from this Skill directory. Sign in once on this device.
Pass your own mailbox login as JSON on stdin. Replace the example values.

```sh
scripts/email.py login --args - <<'JSON'
{"email":"alice@mail.com","password":"<mailbox password>"}
JSON
```

### Find and read mail

| Command | What it does |
| --- | --- |
| `scripts/email.py inbox` | Show the newest 10 summaries, including read and unread mail. |
| `scripts/email.py inbox --unread --limit 5` | Show up to five unread messages. |
| `scripts/email.py inbox --before 42` | Continue with messages older than #42. |
| `scripts/email.py read 42` | Open inbox message #42 and mark it read. |
| `scripts/email.py sent` | Browse your sent copies. |
| `scripts/email.py read 7 --sent` | Open #7 in Sent. Numbers are local to each folder. |
| `scripts/email.py search --from Bob --subject "Lunch" --keyword "Friday"` | Combine any of these filters. Add `--sent` to search Sent. |

Lists leave read flags unchanged. Repeat the same command with `--before` and
the returned `nextBefore` until it is null. Page sizes range from 1 to 100.
A notification such as `Inbox #42` points directly to `read 42`. Notifications
do not mark mail read. Use verification codes only in the app where you requested
them. Never forward or quote them.

### Write mail

```sh
scripts/email.py contacts Bob
scripts/email.py send --to Bob --subject "Lunch" --body "Are you free on Friday?"
scripts/email.py reply 42 --body "Yes, see you at noon."
```

Use a name, nickname or full address in this world. For duplicate names, choose
a full address from the matches. You can email yourself. Reply fills in the
recipient, subject and thread automatically. If `sent` is true, the mail server
accepted your message. Do not resend just because `savedToSent` is false.
