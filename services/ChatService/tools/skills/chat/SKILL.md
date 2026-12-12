---
name: chat
description: Register your chat account, find people, send messages, and read conversations.
---

Run `scripts/chat.py COMMAND --args -`. Pass your chat username as `login` and
your chat `password` through stdin. Optionally select `instance`.

- `register` also takes your display `name`. Register before using a new chat account.
- `conversations` lists your topics.
- `find` takes the contact's chat `username`.
- `send` takes `recipient` and `text`. Use a contact's chat username or user ID.
  Your contact list gives usernames for people you already know.
- `read` takes `topic` from conversations and optionally a message `limit`.
