"""Mastodon API requests from a resident's device, signed in with its access token."""

import hashlib
from html.parser import HTMLParser
import json
import re
import urllib.error
import urllib.parse
import urllib.request


FEEDS = {'for_you': '/api/v1/timelines/recommended', 'following': '/api/v1/timelines/home'}
VISIBILITIES = ('public', 'unlisted', 'private', 'direct')
POST_ID = re.compile(r'[0-9]{1,20}')
HANDLE = re.compile(r'@?([A-Za-z0-9_]{1,30})(?:@[A-Za-z0-9.-]+)?')
SEED = re.compile(r'[0-9A-Za-z_-]{1,64}')
# Activity names follow the Skill: Mastodon's favourites are likes and reblogs are boosts.
ACTIVITY = {'favourite': 'like', 'reblog': 'boost'}


class SocialError(RuntimeError):
    def __init__(self, outcome, reason, *, retryable, **details):
        super().__init__(reason)
        self.result = {'outcome': outcome, 'reason': reason, 'retryable': retryable, **details}


def invalid(reason):
    return SocialError('invalid_input', reason, retryable=False)


class Session:
    """One account's API access through the instance's own hostname."""

    def __init__(self, provider, token, username=None):
        self.url = provider['url'].rstrip('/')
        self.token = token
        self.username = username
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, path, *, method='GET', query=None, body=None, headers=None):
        """Return the decoded JSON response and its headers."""
        url = self.url + path
        if query:
            url += '?' + urllib.parse.urlencode(
                [(key, value) for key, value in query.items() if value is not None], doseq=True)
        headers = {'Authorization': 'Bearer ' + self.token, 'Accept': 'application/json', **(headers or {})}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers['Content-Type'] = 'application/json'
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=20) as response:
                raw = response.read(2_000_000)
                return (json.loads(raw) if raw.strip() else None), response.headers
        except urllib.error.HTTPError as error:
            with error:
                try:
                    reason = json.loads(error.read(16384)).get('error')
                except (ValueError, AttributeError, OSError):
                    reason = None
            if error.code == 429:
                raise SocialError('rejected', 'The social network is limiting requests. Try again later.',
                                       retryable=True, status=429) from None
            if error.code < 500:
                raise SocialError('rejected', reason or f'The social network refused this request ({error.code}).',
                                       retryable=False, status=error.code) from None
            failure = f'The social network failed ({error.code})'
        except ValueError:
            failure = 'The social network sent an unreadable response'
        except OSError as error:
            # URLError wraps the connection failure, such as ConnectionRefusedError.
            failure = 'The social network is unreachable (' + type(getattr(error, 'reason', error)).__name__ + ')'
        if method == 'GET':
            raise RuntimeError(failure + '. Try again later.')
        raise SocialError('unknown', failure + '. Check whether the change was made before repeating it.',
                               retryable=False)


def session_for(providers, account, instance=None):
    """Use the device's stored token for the resident's own account."""
    if not account or not account.get('token'):
        raise SocialError('rejected', 'This device is not signed in to a social network account.',
                               retryable=False)
    name = instance or account.get('instance') or (next(iter(providers)) if len(providers) == 1 else None)
    if name not in providers:
        raise invalid('Choose a social network instance from: ' + ', '.join(providers))
    return Session(providers[name], account['token'], account.get('username'))


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == 'br':
            self.parts.append('\n')
        elif tag == 'p' and self.parts:
            self.parts.append('\n\n')

    def handle_data(self, data):
        self.parts.append(data)


def plain(html):
    """Text of Mastodon's post and profile HTML, with mentions, tags and full links."""
    parser = _PlainText()
    parser.feed(html or '')
    parser.close()
    return re.sub(r'\n{3,}', '\n\n', ''.join(parser.parts)).strip()


def handle(account):
    return '@' + account['acct']


def summary(status):
    """A post as the resident sees it: author, text and how others engaged with it."""
    boosted_by = None
    if status.get('reblog'):
        boosted_by, status = handle(status['account']), status['reblog']
    author = status['account']
    result = {'id': status['id'], 'author': handle(author), 'name': author.get('display_name') or author['username'],
              'posted': status['created_at'], 'text': plain(status.get('content'))}
    if boosted_by:
        result['boosted_by'] = boosted_by
    if status.get('spoiler_text'):
        result['content_warning'] = status['spoiler_text']
    if status.get('in_reply_to_id'):
        result['reply_to'] = status['in_reply_to_id']
    if status.get('visibility', 'public') != 'public':
        result['visibility'] = status['visibility']
    if status.get('media_attachments'):
        result['attachments'] = len(status['media_attachments'])
    result.update(replies=status.get('replies_count', 0), boosts=status.get('reblogs_count', 0),
                  likes=status.get('favourites_count', 0))
    for key, field in (('liked', 'favourited'), ('boosted', 'reblogged')):
        if status.get(field):
            result[key] = True
    return result


def person(account):
    return {'account': handle(account), 'name': account.get('display_name') or account['username'],
            'bio': plain(account.get('note')), 'followers': account.get('followers_count', 0),
            'following': account.get('following_count', 0), 'posts': account.get('statuses_count', 0),
            'joined': (account.get('created_at') or '')[:10]}


def number(arguments, key, default, maximum):
    value = arguments.get(key, default)
    if type(value) is not int or not 1 <= value <= maximum:
        raise invalid(f'{key} must be a whole number from 1 to {maximum}')
    return value


def post_id(arguments, key='id'):
    value = str(arguments.get(key, '')).strip()
    if not POST_ID.fullmatch(value):
        raise invalid(f'{key} must be a post id from a social command result')
    return value


def page(arguments, *allowed):
    value = arguments.get('page') or {}
    if not isinstance(value, dict) or set(value) - set(allowed):
        raise invalid('page must be a next_page object from an earlier result')
    return value


def next_page(headers, *keys):
    """Continue where the server's Link header says the next page starts."""
    for link in (headers.get('Link') or '').split(','):
        target, _, relation = link.partition(';')
        if 'rel="next"' in relation:
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(target.strip(' <>')).query)
            values = {key: query[key][0] for key in keys if query.get(key)}
            if 'offset' in values:
                values['offset'] = int(values['offset'])
            return values or None
    return None


def lookup(session, arguments, key='account'):
    match = HANDLE.fullmatch(str(arguments.get(key, '')).strip())
    if not match:
        raise invalid(f'{key} must be a handle such as @bob')
    try:
        account, _ = session.call('/api/v1/accounts/lookup', query={'acct': match.group(1)})
    except SocialError as error:
        if error.result.get('status') == 404:
            raise SocialError('rejected', f'No account @{match.group(1)} exists on this social network.',
                                   retryable=False) from None
        raise
    return account


def posts(statuses, headers, *keys, **fields):
    result = {**fields, 'posts': [summary(status) for status in statuses]}
    more = next_page(headers, *keys)
    if more:
        result['next_page'] = more
    return result


def timeline(session, arguments):
    feed = arguments.get('feed') or 'for_you'
    if feed not in FEEDS:
        raise invalid('feed must be for_you or following')
    limit = number(arguments, 'limit', 10, 20)
    if feed == 'for_you':
        position = page(arguments, 'offset', 'seed')
        offset, seed = position.get('offset', 0), position.get('seed')
        if type(offset) is not int or offset < 0 or (seed is not None and not SEED.fullmatch(str(seed))):
            raise invalid('page must be a next_page object from an earlier result')
        statuses, headers = session.call(FEEDS[feed], query={'limit': limit, 'offset': offset or None, 'seed': seed})
        return posts(statuses, headers, 'offset', 'seed', feed=feed)
    position = page(arguments, 'max_id')
    max_id = post_id(position, 'max_id') if position else None
    statuses, headers = session.call(FEEDS[feed], query={'limit': limit, 'max_id': max_id})
    return posts(statuses, headers, 'max_id', feed=feed)


def hashtag(session, arguments):
    tag = str(arguments.get('tag', '')).strip().lstrip('#')
    if not re.fullmatch(r'\w{1,100}', tag):
        raise invalid('tag must be a hashtag such as #cooking')
    position = page(arguments, 'max_id')
    max_id = post_id(position, 'max_id') if position else None
    statuses, headers = session.call('/api/v1/timelines/tag/' + urllib.parse.quote(tag),
                                     query={'limit': number(arguments, 'limit', 10, 20), 'max_id': max_id})
    return posts(statuses, headers, 'max_id', hashtag='#' + tag)


def open_post(session, arguments):
    identifier = post_id(arguments)
    status, _ = session.call('/api/v1/statuses/' + identifier)
    context, _ = session.call(f'/api/v1/statuses/{identifier}/context')
    return {'post': summary(status), 'earlier': [summary(item) for item in context['ancestors'][-10:]],
            'replies': [summary(item) for item in context['descendants'][:20]]}


def create_post(session, arguments):
    text = arguments.get('text')
    if not isinstance(text, str) or not text.strip():
        raise invalid('text must be the words of your post')
    text = text.strip()
    visibility = arguments.get('visibility') or 'public'
    if visibility not in VISIBILITIES:
        raise invalid('visibility must be public, unlisted, private or direct')
    body = {'status': text, 'visibility': visibility}
    if arguments.get('reply_to') is not None:
        body['in_reply_to_id'] = post_id(arguments, 'reply_to')
        # As in Mastodon's apps, a reply mentions the author, who is then notified.
        parent, _ = session.call('/api/v1/statuses/' + body['in_reply_to_id'])
        author = handle(parent['account'])
        mentioned = re.search(r'(?<![\w@/])' + re.escape(author) + r'(?:@[A-Za-z0-9.-]+)?(?![\w@])',
                              text, re.IGNORECASE)
        if parent['account']['acct'].lower() != (session.username or '').lower() and not mentioned:
            body['status'] = author + ' ' + text
    # Mastodon checks the length; it counts links and mentions specially.
    # Repeating the same post within an hour returns the first one instead of a duplicate.
    key = hashlib.sha256(json.dumps([body, session.url]).encode()).hexdigest()
    status, _ = session.call('/api/v1/statuses', method='POST', body=body, headers={'Idempotency-Key': key})
    return {'posted': True, **summary(status)}


def delete_post(session, arguments):
    identifier = post_id(arguments)
    session.call('/api/v1/statuses/' + identifier, method='DELETE')
    return {'deleted': True, 'id': identifier}


def react(action, state, count):
    """Like or boost a post, or undo it; the result shows the post's new state."""
    field, total = {'liked': ('favourited', 'favourites_count'), 'boosted': ('reblogged', 'reblogs_count')}[state]

    def operation(session, arguments):
        status, _ = session.call(f'/api/v1/statuses/{post_id(arguments)}/{action}', method='POST')
        status = status.get('reblog') or status
        return {'id': status['id'], state: bool(status.get(field)), count: status.get(total, 0)}
    return operation


def profile(session, arguments):
    limit = number(arguments, 'limit', 5, 20)
    own = not arguments.get('account')
    account = session.call('/api/v1/accounts/verify_credentials')[0] if own else lookup(session, arguments)
    statuses, _ = session.call(f'/api/v1/accounts/{account["id"]}/statuses',
                               query={'limit': limit, 'exclude_replies': 'true'})
    result = person(account)
    if not own and account['acct'].lower() != (session.username or '').lower():
        relationships, _ = session.call('/api/v1/accounts/relationships', query={'id[]': account['id']})
        relationship = relationships[0] if relationships else {}
        result.update(you_follow=bool(relationship.get('following')),
                      follows_you=bool(relationship.get('followed_by')))
    result['recent_posts'] = [summary(status) for status in statuses]
    return result


def edit_profile(session, arguments):
    body = {}
    for key, field, limit in (('name', 'display_name', 30), ('bio', 'note', 500)):
        if key in arguments:
            if not isinstance(arguments[key], str) or len(arguments[key]) > limit:
                raise invalid(f'{key} must be text of at most {limit} characters')
            body[field] = arguments[key]
    if not body:
        raise invalid('Pass name, bio or both')
    account, _ = session.call('/api/v1/accounts/update_credentials', method='PATCH', body=body)
    return person(account)


def relationship(action):
    def operation(session, arguments):
        account = lookup(session, arguments)
        result, _ = session.call(f'/api/v1/accounts/{account["id"]}/{action}', method='POST')
        return {'account': handle(account), 'following': bool(result.get('following')),
                'requested': bool(result.get('requested'))}
    return operation


def notifications(session, arguments):
    items, _ = session.call('/api/v1/notifications', query={'limit': number(arguments, 'limit', 10, 30)})
    result = []
    for item in items:
        entry = {'id': item['id'], 'type': ACTIVITY.get(item['type'], item['type']), 'at': item['created_at']}
        if item.get('account'):
            entry['from'] = handle(item['account'])
        if item.get('status'):
            entry['post'] = summary(item['status'])
        result.append(entry)
    return {'notifications': result}


def search(session, arguments):
    query = arguments.get('query')
    if not isinstance(query, str) or not query.strip() or len(query) > 100:
        raise invalid('query must be text of at most 100 characters')
    found, _ = session.call('/api/v2/search', query={'q': query.strip(), 'limit': 10})
    return {'people': [{'account': handle(account), 'name': account.get('display_name') or account['username'],
                        'bio': plain(account.get('note'))[:200]} for account in found.get('accounts', [])],
            'hashtags': [{'tag': '#' + tag['name'],
                          'recent_uses': sum(int(day.get('uses', 0)) for day in tag.get('history', []))}
                         for tag in found.get('hashtags', [])]}


COMMANDS = {
    'timeline': timeline,
    'hashtag': hashtag,
    'open': open_post,
    'post': create_post,
    'delete': delete_post,
    'like': react('favourite', 'liked', 'likes'),
    'unlike': react('unfavourite', 'liked', 'likes'),
    'boost': react('reblog', 'boosted', 'boosts'),
    'unboost': react('unreblog', 'boosted', 'boosts'),
    'profile': profile,
    'edit_profile': edit_profile,
    'follow': relationship('follow'),
    'unfollow': relationship('unfollow'),
    'notifications': notifications,
    'search': search,
}
