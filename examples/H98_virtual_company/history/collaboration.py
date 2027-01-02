"""Publish case notes and original reconciliations in the existing employee tools."""
import json
from html import escape
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from integrations import basic, request, Unavailable

ROOT = Path(__file__).parent


def history_pages(cfg):
    src = cfg['knowledge']
    headers = {'Authorization': 'Token ' + src['token_id'] + ':' + src['token_secret']}
    def api(path, data=None):
        return request(src['url'] + '/api/' + path, data, headers=headers)

    people = {p['id']: p['lastName'] + p['firstName'] for p in json.loads((ROOT/'employees.json').read_text())}
    notes = json.loads((ROOT/'knowledge.json').read_text())
    for name in sorted({r['book'] for r in notes}):
        matches = api('books?' + urlencode({'filter[name]': name}))['data']
        book = next((b for b in matches if b['name'] == name), None) or api('books', {'name': name})
        existing = {p['name'] for p in api('books/' + str(book['id']))['contents']}
        for r in notes:
            if r['book'] != name or r['title'] in existing:
                continue
            byline = f"{people[r['author']]}（{r['author']}） · {r['at']}"
            html = '<p>' + escape(byline) + '</p>' + ''.join(
                '<p>' + escape(part).replace('\n', '<br>') + '</p>' for part in r['body'].split('\n\n'))
            api('pages', {'book_id': book['id'], 'name': r['title'], 'html': html})


def report_folder(root, headers):
    # An old Nextcloud volume can survive a rebuild of the initializer. Reuse
    # its folder so the existing shares and any manual edits stay intact.
    previous = '/澄栈业务对账'
    overview = root + quote(previous + '/00 对账总览.md')
    try:
        with urlopen(Request(overview, method='HEAD', headers=headers), timeout=20):
            return previous
    except HTTPError as error:
        if error.code != 404:
            raise
        return '/支付宝业务对账'


def history_files(cfg):
    cloud = cfg['cloud']
    headers = {'Authorization': basic(cloud['user'], cloud['password']), 'OCS-APIRequest': 'true'}
    users = request(cloud['url'] + '/ocs/v2.php/cloud/users?format=json', headers=headers)
    if not set(cfg['employees']).issubset(users['ocs']['data']['users']):
        raise Unavailable('Employee accounts are still being provisioned')
    root = cloud['url'] + '/remote.php/dav/files/' + quote(cloud['user'])
    folder = report_folder(root, headers)
    base = root + quote(folder)
    def upload(url, method, data, exists):
        try:
            with urlopen(Request(url, data=data, method=method, headers={
                    **headers, 'If-None-Match': '*'}), timeout=45):
                pass
        except HTTPError as error:
            if error.code not in exists:
                raise
    upload(base, 'MKCOL', None, (405, 412))
    for path in sorted((ROOT/'files').iterdir()):
        upload(base + '/' + quote(path.name), 'PUT', path.read_bytes(), (412,))
    shares = cloud['url'] + '/ocs/v2.php/apps/files_sharing/api/v1/shares?format=json'
    existing = request(shares + '&' + urlencode({'path': folder}), headers=headers)['ocs']['data']
    for user in cfg['employees']:
        if not any(r['share_with'] == user for r in existing):
            result = request(shares, {'path': folder, 'shareType': 0, 'shareWith': user, 'permissions': 1},
                             headers=headers, form=True)
            if result['ocs']['meta']['status'] != 'ok':
                raise Unavailable('Cloud folder sharing is still pending')
