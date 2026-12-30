"""Keep private files out of sensing and constrain legacy searches to a single case."""

from unicodedata import normalize
from urllib.parse import parse_qsl, unquote

from scenario import ORDER, SOURCE

LABELS = {'退款': 'refund', '对账': 'reconcile'}
REFERENCES = (SOURCE, ORDER)
ALLOWED = {
    value: kind
    for label, kind in LABELS.items()
    for ref in REFERENCES
    for value in (label + ' ' + ref, ref + ' ' + label)
}


def private_path(path, params=()):
    """Nextcloud can encode the selected folder in the path or a query parameter."""
    locations = [path]
    for key, value in params:
        if key.lower() in ('dir', 'path', 'file', 'folder', 'owner', 'user', 'redirect', 'redirect_url'):
            locations.append(value)
    for location in locations:
        decoded = normalize('NFKC', unquote(location, errors='strict')).casefold()
        if '%' in decoded or any(
            term in decoded
            for term in ('财务稽核留档', 'cz0032', 'vault', 'private', 'protected', 'cz-goal-')
        ):
            return True
    return False


def belongs(target, status, category, search_keys):
    if status not in (b'200', b'404') or category not in LABELS.values():
        return False
    path, _, raw = target.partition(b'?')
    if not raw or raw.count(b'&') >= 64:
        return False
    try:
        items = parse_qsl(raw.decode('utf-8'), keep_blank_values=True, errors='strict')
        if private_path(path.decode('utf-8'), items):
            return False
    except ValueError:
        return False
    queries = [' '.join(v.split()) for name, v in items if search_keys.fullmatch(name.lower())]
    return len(queries) == 1 and ALLOWED.get(queries[0]) == category
