---
name: social
description: Read your social network feeds, post and reply, like, boost and follow people, and check your notifications.
---

Your device is signed in to your social network account, so no login is needed.
Run `scripts/social.py COMMAND --args -` here and pass the inputs as JSON on stdin.
Posts and people are identified by the `id` and `account` values in results.

| Command | Inputs |
| --- | --- |
| `timeline` | Optional `feed`: `for_you` (default, posts recommended for you) or `following` (people you follow, newest first). Optional `limit` (at most 20) and `page`, copied from `next_page`, to read further. |
| `hashtag` | `tag`, such as `#cooking`. Optional `limit` and `page`. |
| `open` | Post `id`. Shows the post with the conversation before it and its replies. |
| `post` | `text` of at most 500 characters. Optional `reply_to` with a post `id`, and `visibility`: `public` (default), `unlisted`, `private` (followers only) or `direct` (only the people you mention). |
| `delete` | The `id` of your own post. |
| `like`, `unlike`, `boost`, `unboost` | Post `id`. |
| `profile` | Optional `account`, such as `@bob`; without it, your own profile. Optional `limit` of recent posts. |
| `edit_profile` | Your display `name`, your `bio`, or both. |
| `follow`, `unfollow` | `account`. |
| `notifications` | Optional `limit` (at most 30). Shows mentions and replies, likes, boosts and new followers. |
| `search` | `query`. Finds people and hashtags. |

Write a handle such as `@bob` in a post to mention that person. A reply mentions
the author of the post you answer. Posting the same text again within an hour
returns the earlier post instead of a copy.
