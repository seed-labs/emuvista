---
name: chat
description: Register or sign in to Chat, find people by chat username, manage friends and private remarks, and exchange private messages.
---

Run `scripts/chat.py` from this directory. Add `--instance NAME` if several chat servers are available.

## Your account

Use your own chat username. Supply one line with your password on standard input
for registration or login. A new login attempt signs out the previous account.

| Command after `scripts/chat.py` | Action |
| --- | --- |
| `register --username alice --name Alice` | Create an account with a public nickname and sign in. |
| `login --username alice` | Sign in to an existing account on this device. |
| `logout` | Sign out and stop chat notifications on this device. |

Usernames use 4–32 letters, digits, dots, underscores or dashes and start with a
letter or digit. Nicknames can repeat. Passwords need at least six characters.

## Friends

Knowing a username does not make someone a friend. Use the exact username for
account lookup and invitations. The other person needs to register first.

| Command | Action |
| --- | --- |
| `find bob2026` | Check the person's nickname and friendship status. |
| `add_friend bob2026` | Invite this person. Wait for acceptance before messaging. |
| `friend_requests` | Check incoming and outgoing requests. |
| `accept_friend bob2026` | Accept an incoming request. |
| `reject_friend bob2026` | Decline an incoming request. |
| `contacts` | List your friends, including their usernames, nicknames and private remarks. |
| `remark bob2026 --name "Work Bob"` | Give a friend a name only you see. Pick a unique remark in your contacts. |
| `remove_friend "Work Bob"` | Remove a friend and stop private messages. |

If you add someone back and they still grant access, `restored` means you can
chat again immediately. A `request_sent` result means you must wait for approval.

## Messages

Use your private remark for a friend. If you have not set one, use their
nickname. If names match more than one person, select the intended account
with `@username`, such as `@bob2026`.

| Command | Action |
| --- | --- |
| `send --to "Work Bob" --text "Free for lunch?"` | Send a private message of up to 2,000 characters. |
| `conversations` | Preview the latest messages and unread counts, most recent first. |
| `conversations --unread` | Show only conversations with unread messages. |
| `read --with "Work Bob"` | Open the conversation and mark messages read through the newest one displayed. |
| `read --with "Work Bob" --page 2 --limit 10` | Read the previous ten messages in chronological order. |

Both lists support `--page` and `--limit` (1–30, default 10). Start at page 1
and increase the page number when `more` is true. Notifications and conversation
previews leave messages unread.
