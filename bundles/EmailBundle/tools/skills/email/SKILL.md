---
name: email
description: Check your inbox, send email, or reply using your own mailbox.
---

Run commands from this Skill directory. Pass your email address and mailbox
password in the input JSON. Use `--args -` so credentials are read from stdin.

- `scripts/email.py inbox --args -` reads the latest messages. Supply `email` and `password`.
- `scripts/email.py send --args -` sends a message. Also supply `recipient`, `subject`,
  and `body`. You can send mail to yourself. For a reply, pass the original `messageId` as `inReplyTo`.

The response identifies the sent message and reports whether a copy was saved to Sent.
