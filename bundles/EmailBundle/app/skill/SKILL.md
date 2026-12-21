---
name: email
description: Browse, search, read and manage mail, follow conversations, send messages, reply and forward.
---

Your mailbox is ready on this device. Run `scripts/email.py inbox` from this Skill directory.
Use one full email address for each `--from` or `--to`, including when you email yourself.

### Find and read mail

| Command | What it does |
| --- | --- |
| `scripts/email.py inbox` | List the newest 10 messages with short previews and an unread count. |
| `scripts/email.py inbox --unread --limit 5` | List up to five unread messages. |
| `scripts/email.py inbox --before 42` | Continue with messages older than #42. |
| `scripts/email.py sent` | Browse sent copies. |
| `scripts/email.py search --from bob@mail.com --subject "Lunch" --keyword "Friday"` | Combine any of these filters. |
| `scripts/email.py search --sent --to bob@mail.com` | Find messages sent to this address. |
| `scripts/email.py read 42` | Open Inbox #42 and mark it read. |
| `scripts/email.py thread 42` | Show the linked replies from Inbox and Sent in chronological order. |

Numbers are local to each folder. A notification for Inbox #42 means `read 42`.
For a number from Sent, add `--sent` to any numbered command, such as `read 7 --sent`.
Notifications, lists and thread views leave read flags unchanged.

Lists return `total` and `unreadCount` for all matching messages. To see older mail,
repeat the filters with `--before` and the returned `nextBefore` until it is null.
Use `--limit` to request 1 to 100 messages per page.

### Write mail

```sh
scripts/email.py send --to bob@mail.com --subject "Lunch" --body "Free on Friday?"
scripts/email.py reply 42 --body "Yes, see you at noon."
scripts/email.py reply 7 --sent --body "Let's meet at the cafe."
scripts/email.py forward 42 --to carol@mail.com --body "Can you join us?"
```

Reply uses the original reply address, or the original recipient for a sent message.
Forward includes the original text and an optional note. Attachments are omitted.
Open verification mail with `read` and use codes only in the app where you requested
them. Never forward or quote them.

If `sent` is true, the server accepted the message. Do not resend just because
`savedToSent` is false. If sending was interrupted before confirmation, check Sent
and confirm with the recipient before sending again. A missing copy alone does
not mean the message failed.

### Manage mail

```sh
scripts/email.py mark 42 unread
scripts/email.py mark 42 read
scripts/email.py delete 42
```

Delete moves only the selected message to Trash. Other messages in the conversation stay in place.

### Recover from errors

Failed commands return `error` and `hint`. Use the hint to correct the input or
check the mailbox before repeating an action. If the mail service is offline,
wait until it is available. Run `scripts/email.py COMMAND --help` for syntax.
