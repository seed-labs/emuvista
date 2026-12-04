# Chat tools

Register the exported package with `agents.addToolsFrom(chat)`. Configure a reachable chat hostname with `chat.setHostname(...)` before export, or export after addresses have been resolved. The package declares websocket-client 1.8.0. Each invocation opens a connection in the Agent container and authenticates using the current persona. Registration uses the configured name, username and password to create the account. Optional `instance` selects an exported server.

| Tool | Arguments apart from instance | Purpose |
| --- | --- | --- |
| chat.register | none | Create the personal account or verify its configured credentials if it already exists |
| chat.find | username | Find a registered user ID |
| chat.conversations | none | Discover conversations and group IDs |
| chat.create_group | name | Create an invitation-only group |
| chat.invite | topic, user | Invite an ordinary member |
| chat.join_group | topic | Accept a group invitation |
| chat.members | topic | List the group subscriptions visible to this account |
| chat.send | recipient, text | Send a private or group message and obtain its sequence |
| chat.inbox | none | Collect unread incoming messages and issue read receipts |
| chat.read | topic, optional limit, since, before | Browse history without sending a read receipt |
| chat.read_status | topic, sequence | Compare visible members’ read/receive progress with a group message |
| chat.leave_group | topic | Unsubscribe the current account, subject to Tinode permissions |

## Manual check with two Agents

1. Register Alice and Bob with different personal chat accounts. As Alice, create a group, find Bob and invite his user ID. As Bob, list conversations and join the group.
2. As Alice, call `chat.members` and send text to the group. Keep the sequence from the send result.
3. As Bob, call `chat.inbox({})` and check the topic, sender and text. As Alice, call `chat.read_status` with the group and sequence. Read receipts report client progress. Missing counters return unknown. The caller is excluded, and the result covers only subscriptions returned by the server.
4. To browse older history use the smallest sequence from the previous page as `before`. The lower bound `since` is inclusive and `before` is exclusive. As Bob, leave the group and check membership again from Alice.

The inbox can repeat messages after an interrupted read receipt. Concurrent calls can observe the same unread snapshot. Membership discovery and receipts are subject to server visibility and list limits.

From the emuvista root run `python -B tests/test_chat_agent_tools.py -v` for the offline registry and protocol checks.
