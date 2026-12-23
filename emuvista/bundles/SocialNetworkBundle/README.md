# SocialNetworkBundle

Deploys Mastodon's development version (the `main` branch setup in Mastodon's `.devcontainer`): Puma web, streaming, Sidekiq, PostgreSQL 14, Redis, an nginx gateway and an account initializer. Each component owns an emulated IP and uses the emulated router. DNS is provided by the example's infrastructure.

| Built-in administrator | Sign-in email | Password |
| --- | --- | --- |
| `@admin` (Owner) | `admin@social.com` | `mastodonadmin` |

```python
from emuvista.bundles.SocialNetworkBundle import SocialNetworkBundle

emu.render()
social = SocialNetworkBundle(emu, resolver='10.150.0.54')
social.setHostname('social.com')
social.setInitialConfiguration('accounts.json')
social.addInternalNetwork('162', 'net0',
    [f'10.162.0.{i}' for i in range(10, 17)], '10.162.0.254')
social.enableHostAccess(8450)
# Optional: social.setSavePath('./social-state')
compiler.addContainerBundle(social)
emu.compile(compiler, './output', override=True)
```

Build the Mastodon image first, with BuildKit (Docker's default builder):

```sh
docker compose -f docker_images/social/compose.yml build
```

Then run `DOCKER_BUILDKIT=0 docker compose build` and `docker compose up -d` in `output`. SEED's router and host images need the legacy builder.

It builds `handsonsecurity/emuvista-mastodon-dev:main` from a local Mastodon checkout: `mastodon` beside this repository, or the absolute path in `MASTODON_SOURCE`. The image merges the checkout's `.devcontainer/Dockerfile` (base image, Node.js from `.nvmrc`, OS packages) and does `bin/setup`'s gem and JavaScript installation at build time, because emulated hosts cannot reach package registries. It also builds the development frontend into `public/packs-dev`, which Mastodon serves when no Vite dev server is running. Override image references using `SocialNetworkBundle(emu, images={role: reference})`; the `mastodon` key sets web, streaming, Sidekiq and the initializer together.

`setHostname(name)` sets Mastodon's `LOCAL_DOMAIN`, defaulting to `social.com`. Configure its DNS A record separately, pointing at the gateway. Accounts are `@user@<hostname>`. `getURL()` returns the internal HTTP URL and `getAdminCredentials()` the administrator above.

`setInitialConfiguration(path_or_dict)` supplies an optional `title`, an optional `registrations` mode (`open`, `approved` or `none`, Mastodon's default) and `users`. Users define `username` (lowercase letters, digits and underscores), `email` and `password` (8 to 72 characters), plus optional `display_name`, `note`, `role` (`Moderator`, `Admin` or `Owner`), `follows` (other configured usernames or `admin`) and `posts` (public statuses of up to 500 characters). `addUser(user)` adds one user before compilation. The server hostname is configured separately with `setHostname()`.

On first startup the initializer runs `bin/rails db:prepare`, which loads the schema and Mastodon's development seeds, including `admin@<hostname>` / `mastodonadmin`. It then creates the configured users the same way as Mastodon's `example/create_user.rb`: confirmed, approved and bypassing registration checks. It updates profiles, follows and posts once. Later startups apply pending migrations and keep existing accounts, passwords and data.

Mastodon components share one emulated subnet. Their ordered roles are `gateway`, `web`, `streaming`, `sidekiq`, `db`, `redis`, `initialize`. The required `resolver` argument identifies an existing DNS resolver. Call `addInternalNetwork()` once after `emu.render()`, with seven free addresses; components appear on the Internet Map as hosts of that AS.

Every component runs in a derived image written by `prepare_image()` in `bundles/container.py`, as in the other bundles. It adds `iproute2` and `ping` with `apt-get` or `apk` when the image lacks them, and needs SeedEmu with `PreparedContainer.setDockerfileLines()` (commit `5be3bb5a` or later). PostgreSQL 14 and Redis 7 use Debian variants of the devcontainer's Alpine images.

| Component | Port | Notes |
| --- | --- | --- |
| `gateway` | 80 | nginx; `/api/v1/streaming` to streaming, everything else to web |
| `web` | 3000 | `bundle exec puma -C config/puma.rb` |
| `streaming` | 4000 | `node ./streaming/index.js` |
| `sidekiq` | — | `bundle exec sidekiq` |
| `db` | 5432 | `postgres:14-bookworm`, generated password |
| `redis` | 6379 | `redis:7-bookworm` |
| `initialize` | — | `db:prepare` and account initialization, then exits |

Emulated clients use `http://<hostname>`, with WebSocket streaming at `ws://<hostname>/api/v1/streaming`. Only the gateway publishes a browser port, bound to `127.0.0.1`. That endpoint rewrites Mastodon's absolute `http://<hostname>/` links in pages, API results and redirects to the browser's localhost address, and points the web app at HTTP streaming (server-sent events), which is rewritten in the same way. Internal clients receive unmodified responses.

Development mode is kept: detailed errors, development logging and the development seed. Outgoing mail is not sent; it is listed at `/letter_opener`, where new users find their confirmation links. Elasticsearch search and LibreTranslate from the devcontainer are not deployed. `ALLOWED_PRIVATE_ADDRESSES=10.0.0.0/8` lets Mastodon fetch link previews from other emulated services. The software update check is disabled.

The image adds a recommended timeline to Mastodon's API. `GET /api/v1/timelines/recommended` returns Status entities like the other timelines, for a signed-in user with the `read` or `read:statuses` scope. Candidates are public, top-level posts by other accounts, filtered like the public timeline (blocks, mutes, domain blocks, suspended and silenced authors, chosen languages), from the last 30 days unless a strategy narrows that. The `strategy` parameter chooses their order, and `X-Recommendation-Strategy` names the strategy used; an unknown strategy returns 422. Pages use `limit` (default 20, at most 40) and `offset`.

| Strategy | Order |
| --- | --- |
| `random` (default) | Random, following `seed`. A request without a seed gets a new order and returns its seed in `X-Recommendation-Seed`; the `Link` header's next and previous pages keep it, so pages neither repeat nor skip posts. |
| `popularity` | Engagement per age among the 1,000 newest candidates: (favourites + 2 × boosts + replies) / (hours since posting + 2)^1.5, newest first on ties. Scores are computed for each request, so a post can move between pages when it gets new interactions. |
| `for_you`, `for_you_in_network`, `for_you_engagement`, `for_you_social_proof` | Personalized from the viewer's and other accounts' interactions, as described below. |

`for_you` follows the open-source recommenders of X and Bluesky. For a new list it collects posts of the last 7 days from five sources: the newest posts by followed accounts, posts liked by accounts that like the same posts as the viewer, posts that followed accounts liked or boosted, posts with tags that the viewer follows or interacts with, and popular posts. It drops posts that the viewer was served in the last 24 hours (they come last if too few others are left), liked, boosted, replied to or bookmarked, posts by authors they reported and posts that their filters hide. Each remaining post gets features (affinity with the author from likes, boosts, replies, bookmarks and opens, decaying over time; followed accounts' likes and boosts; tag and co-like matches; counts, velocity and age; how often accounts muted, blocked, reported or unfollowed the author), a probability for eight actions (like, boost, reply, author reply, profile open, thread open, negative feedback, report) and a score that weighs them with X's 2023 weights. Reranking then spreads out authors, discounts out-of-network posts and boosts rarely served authors. The list of 200 posts is cached for 30 minutes under the session's `seed`, so its pages neither repeat nor skip posts; a request without a seed starts a new list.

The settings, including the action probabilities' base rates and coefficients, are in `config/emuvista/for_you.yml` in the image's overlay. Each entry under `variants` is a strategy name of its own: `for_you_in_network` keeps followed accounts only, `for_you_engagement` scores only likes, boosts and replies, and `for_you_social_proof` requires a followed account's like or boost on out-of-network posts. Set `FOR_YOU_CONFIG` in the web container to read another file; it is read again whenever it changes.

Every served post, whatever the strategy, is recorded in the `emuvista_impressions` table: viewer, post, author, strategy, session, position and, for `for_you`, sources, features, probabilities and scores. Thread opens (`GET /api/v1/statuses/:id/context`), post opens, profile opens (`GET /api/v1/accounts/:id/statuses`) and unfollows are recorded in `emuvista_events`; `for_you` counts the opens as clicks and unfollows as negative feedback. `bin/rails "emuvista:for_you:explain[alice]"` in the web container prints an account's ranking with these details, without caching or recording it.

`setRecommendationStrategy(name)` sets the strategy for requests that name none, through `RECOMMENDED_TIMELINE_DEFAULT_STRATEGY`; without it the image's default is `random`. E99 sets `for_you` unless `--social-strategy` chooses another.

## Access tokens and agent tools

Mastodon accepts no passwords through its API (its OAuth server offers only the authorization-code and client-credentials grants), so scripted clients sign in with access tokens. `getAccessToken(username)` returns one for a configured user or `admin`, before compilation. The initializer issues it as a token of an `EmuVista device` application that the user owns, with the `read` and `write` scopes, the same kind of token as Mastodon's **Preferences → Development** page shows. Tokens are issued on every startup if missing, so they can be added when resuming saved state. With `setSavePath`, call it before `getAccessToken`; the tokens are kept in `tokens.json` there and stay valid on resume.

```python
social.addUser({'username': 'alice', 'email': 'alice@mail.com', 'password': 'SocialDemoPass123!'})
token = social.getAccessToken('alice')
# curl -H "Authorization: Bearer $token" http://social.com/api/v1/timelines/recommended
```

`getAgentTools()` exports the `social` tool package for AgentService. A resident's account is `{'username': ..., 'token': ...}`; its device is signed in with the token, which stays out of the model's prompt and logs. The package contains:

- The `social` Skill for DeepSeek Harness (`tools/skills/social/`) and the same operations as LangChain tools (`tools.json`), both using `tools/skills/social/scripts/client.py`. These include the `for_you` feed (the recommended timeline, with the server's strategy) and the `following` feed (home timeline), hashtags, opening a post with its thread, posting and replying, deleting, likes, boosts, profiles, profile editing, follows, notifications and search for people and hashtags. Opening threads and profiles creates the events that `for_you` uses. A reply mentions the author of the post it answers, as Mastodon's apps do, so the author is notified. Posts carry an `Idempotency-Key`, so a repeated post within an hour returns the first one.
- A notification receiver (`tools/notifications.mjs`) that reads `/api/v1/streaming/user/notification` as server-sent events. Mentions, including replies, and new followers wake a DSH resident; likes and boosts wait until the resident reads its notifications. Edit `MESSAGES` in the receiver to change which notification types wake residents.

## Saved state

Without `setSavePath`, recompilation uses fresh temporary state outside the output directory. Explicit saved state includes the database, Redis, uploaded media, development mail, initialization marker, generated secrets and access tokens. Stop the stack before recompiling; resume with the same configuration and network.

See [H25](../../../examples/H25_social_network_service/README.md) for accounts and browser use, and [H99](../../../examples/H99_virtual_world/README.md) and [E99](../../../experiments/E99_virtual_world_with_agents/README.md) for the social network in the virtual world.
