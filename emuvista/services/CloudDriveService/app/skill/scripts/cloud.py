#!/usr/bin/python3 -I
"""Browse, transfer and share files on the resident's cloud drive."""

import argparse
from base64 import b64encode
import codecs
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from http.client import HTTPException
from itertools import count
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
from tempfile import NamedTemporaryFile
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4
from xml.etree import ElementTree
from xml.sax.saxutils import escape


CONFIG = Path('/etc/emuvista-agent/config.json')
PREVIEW_BYTES = 4096
DAV = '/remote.php/dav'
SHARING = '/ocs/v2.php/apps/files_sharing/api/v1/'
PROPERTIES = '<d:prop><d:resourcetype/><d:getcontentlength/><d:getlastmodified/></d:prop>'


class DriveError(RuntimeError):
    def __init__(self, message, hint):
        super().__init__(message)
        self.hint = hint


def remote_path(value, *, allow_root=False):
    if not value.startswith('/') or '..' in value.split('/') or '\x00' in value:
        raise DriveError('Invalid drive path.', 'Use an absolute path such as /Work/report.pdf without "..".')
    path = PurePosixPath('/' + value.lstrip('/'))
    if path == PurePosixPath('/') and not allow_root:
        raise DriveError('Choose a file or folder within the drive.', 'Run files to see your folders.')
    return str(path)


def local_path(value):
    if value.strip():
        try:
            return Path(value).expanduser()
        except RuntimeError:
            pass
    raise DriveError('Invalid local path.', 'Use a path on your device, such as ~/Downloads or ~/report.txt.')


def page(items, args):
    start = (args['page'] - 1) * args['limit']
    end = start + args['limit']
    return {'items': items[start:end], 'total': len(items), 'page': args['page'], 'more': end < len(items)}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, url):
        return None


class Drive:
    """Use WebDAV for files and the drive's sharing API for people and permissions."""

    def __init__(self, provider, account):
        self.url = provider['url'].rstrip('/')
        self.username = account['username']
        self.home = DAV + '/files/' + quote(self.username, safe='')
        auth = b64encode((self.username + ':' + account['password']).encode()).decode()
        self.http = build_opener(ProxyHandler({}), NoRedirect())
        self.http.addheaders = [('Authorization', 'Basic ' + auth)]

    def request(self, method, endpoint, body=None, **headers):
        request = Request(self.url + endpoint, data=body, headers=headers, method=method)
        try:
            return self.http.open(request, timeout=60)
        except HTTPError as error:
            error.close()
            status = error.code
        if status == 401:
            raise DriveError('The drive rejected this account.', 'Check the saved drive login and run login again.')
        if status == 403:
            raise DriveError('You do not have permission for this action.',
                             'Check shared_with_me or ask the owner for edit access.')
        if status == 404 and endpoint.startswith(self.home + '/'):
            path = unquote(endpoint[len(self.home):])
            raise DriveError(f'File or folder not found: {path}',
                             f'Check the name with files "{PurePosixPath(path).parent}" or run shared_with_me.')
        if status == 404:
            raise DriveError('Share not found.', 'Check shared_by_me for the current path and recipient.')
        if status == 409:
            raise DriveError('The destination folder is missing or unavailable.',
                             'Use files to check the parent folder and mkdir to create it if needed.')
        if status == 405 and method == 'MKCOL':
            raise DriveError('That name is already in use.', 'Choose a different name or open the existing folder.')
        if status == 412 and method in ('MOVE', 'COPY'):
            raise DriveError('The destination already exists.', 'Choose another name or a different folder.')
        if status == 412:
            raise DriveError('The destination already exists.', 'Choose another name or add --overwrite to replace a file.')
        if status in (413, 507):
            raise DriveError('The drive cannot store this file.', 'Check available space or upload a smaller file.')
        if status == 423:
            raise DriveError('The file is locked.', 'Wait for the other operation to finish, then check the file.')
        raise DriveError(f'The drive rejected the request (HTTP {status}).',
                         'Check the path, username and permissions before trying again.')

    def dav(self, method, path, body=None, **headers):
        return self.request(method, self.home + quote(path), body, **headers)

    def entries(self, path, query=None, depth=1):
        if query is None:
            body = f'<d:propfind xmlns:d="DAV:">{PROPERTIES}</d:propfind>'
            response = self.dav('PROPFIND', path, body.encode(), Depth=str(depth),
                                **{'Content-Type': 'application/xml'})
        else:
            body = f'''<d:searchrequest xmlns:d="DAV:"><d:basicsearch>
                <d:select>{PROPERTIES}</d:select>
                <d:from><d:scope><d:href>/files/{escape(self.username)}/</d:href>
                <d:depth>infinity</d:depth></d:scope></d:from>
                <d:where><d:like caseless="yes"><d:prop><d:displayname/></d:prop>
                <d:literal>%{escape(query)}%</d:literal></d:like></d:where>
                </d:basicsearch></d:searchrequest>'''
            response = self.request('SEARCH', DAV + '/', body.encode(), **{'Content-Type': 'application/xml'})

        with response:
            root = ElementTree.parse(response)
        prefix = unquote(self.home) + '/'
        entries = []
        for item in root.findall('{DAV:}response'):
            href = unquote(urlsplit(item.findtext('{DAV:}href')).path)
            if not href.startswith(prefix):
                continue
            name = '/' + href.removeprefix(prefix).rstrip('/')
            folder = item.find('.//{DAV:}collection') is not None
            entry = {'name': PurePosixPath(name).name, 'path': name, 'type': 'folder' if folder else 'file'}
            modified = item.findtext('.//{DAV:}getlastmodified')
            if modified:
                entry['modified'] = parsedate_to_datetime(modified).isoformat()
            if not folder:
                entry['bytes'] = int(item.findtext('.//{DAV:}getcontentlength') or 0)
            entries.append(entry)
        return entries

    def details(self, path):
        entries = self.entries(path, depth=0)
        if not entries:
            raise DriveError(f'Cannot open {path}.', 'Check the exact path with files.')
        return entries[0]

    def browse(self, path, query, args):
        items = []
        for item in self.entries(path, query):
            if not query and item['path'] == path:
                if item['type'] == 'file':
                    raise DriveError('This path is a file.', 'Use read for a text preview or download a copy.')
                continue
            items.append(item)
        items.sort(key=lambda item: (item['type'] != 'folder', item['path'].casefold()))
        return {'path': path, **page(items, args)}

    def change_path(self, command, path, args):
        if command == 'rename':
            name = args['name']
            if not name.strip() or '/' in name or name in ('.', '..'):
                raise DriveError('Invalid new name.', 'Use --name with just a file or folder name, such as report.pdf.')
            target = str(PurePosixPath(path).with_name(name))
        else:
            folder = remote_path(args['to'], allow_root=True)
            target = str(PurePosixPath(folder) / PurePosixPath(path).name)
        if target == path or target.startswith(path + '/'):
            raise DriveError('The destination is the current item or inside it.', 'Choose a different name or folder.')
        method = 'COPY' if command == 'copy' else 'MOVE'
        destination = self.url + self.home + quote(target)
        with self.dav(method, path, Destination=destination, Overwrite='F') as response:
            if response.status == 207:
                raise DriveError('Some items could not be changed.', 'Check both folders before repeating the action.')
        return {'path': target}

    def put(self, path, content, size, overwrite=False):
        headers = {'Content-Type': 'application/octet-stream', 'Content-Length': str(size)}
        if not overwrite:
            headers['If-None-Match'] = '*'
        with self.dav('PUT', path, content, **headers) as response:
            return response.status

    def upload(self, args):
        source = local_path(args['path'])
        if not source.is_file():
            raise DriveError('Local file not found.', 'Choose a file on this device, such as ~/Documents/report.pdf.')
        folder = remote_path(args['to'], allow_root=True)
        target = remote_path(str(PurePosixPath(folder) / source.name))
        with source.open('rb') as content:
            size = os.fstat(content.fileno()).st_size
            status = self.put(target, content, size, args['overwrite'])
        return {'path': target, 'bytes': size, 'replaced': status == 204}

    def read(self, path):
        info = self.details(path)
        if info['type'] != 'file':
            raise DriveError('This path is a folder.', 'Use files to choose a text file inside it.')
        with self.dav('GET', path) as response:
            content = response.read(PREVIEW_BYTES + 1)
        more = len(content) > PREVIEW_BYTES
        try:
            preview = codecs.getincrementaldecoder('utf-8-sig')().decode(content[:PREVIEW_BYTES], final=not more)
        except UnicodeDecodeError:
            preview = None
        if preview is None or '\x00' in preview:
            raise DriveError('This file is not UTF-8 text.', 'Use download to open it on your device.')
        result = {'path': path, 'bytes': info['bytes'], 'preview': preview, 'truncated': more}
        if more:
            result['hint'] = 'Use download to read the entire file on your device.'
        return result

    def download(self, path, args):
        folder = local_path(args['to'])
        if folder.exists() and not folder.is_dir():
            raise DriveError('The local destination is a file.', 'Use --to with a local directory such as ~/Downloads.')
        name = PurePosixPath(path).name
        target = folder / name
        if target.is_dir():
            raise DriveError('A local folder has the same name as this file.', 'Choose a different folder with --to.')
        if not args['overwrite'] and target.exists():
            raise FileExistsError
        info = self.details(path)
        if info['type'] != 'file':
            raise DriveError('This path is a folder.', 'Use files to choose a file to download.')
        folder.mkdir(parents=True, exist_ok=True)
        # Stage beside the destination so an interrupted request cannot replace a good copy.
        with self.dav('GET', path) as response, NamedTemporaryFile(dir=folder, delete=False) as output:
            temporary = Path(output.name)
            try:
                shutil.copyfileobj(response, output)
                size = output.tell()
                output.close()
                if size != info['bytes']:
                    raise DriveError('The file changed or the download was interrupted.', 'Check files and download again.')
                if args['overwrite']:
                    temporary.replace(target)
                else:
                    os.link(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
        return {'path': path, 'localPath': str(target), 'bytes': size}

    def sharing(self, resource, method='GET', **params):
        endpoint = SHARING + resource + '?format=json'
        body = None
        if method == 'GET' and params:
            endpoint += '&' + urlencode(params)
        elif params:
            body = urlencode(params).encode()
        headers = {'OCS-APIRequest': 'true', 'Accept': 'application/json',
                   'Content-Type': 'application/x-www-form-urlencoded'}
        with self.request(method, endpoint, body, **headers) as response:
            ocs = json.load(response)['ocs']
        if ocs['meta']['statuscode'] not in (100, 200):
            raise DriveError('Sharing request rejected.', 'Check the username with find and your access in shared_by_me.')
        return ocs['data']

    def find(self, query):
        matches = {}
        # The drive limits directory searches to 25 results per request.
        for number in count(1):
            data = self.sharing('sharees', search=query, itemType='file', shareType=0, page=number, perPage=25)
            users = data['exact']['users'] + data['users']
            for user in users:
                username = user['value']['shareWith']
                matches[username] = {'username': username, 'name': user['label']}
            if len(users) < 25:
                break
        return list(matches.values())

    def shares(self, incoming):
        params = {'shared_with_me': 'true'} if incoming else {}
        return [item for item in self.sharing('shares', **params) if item['share_type'] == 0]

    def list_shares(self, incoming, args):
        items = []
        for share in self.shares(incoming):
            item = {'type': share['item_type'], 'path': share['path'],
                    'permission': 'edit' if share['permissions'] & 2 else 'read'}
            if incoming:
                item.update(path=share['file_target'] or share['path'], sender=share['uid_owner'],
                            name=share['displayname_owner'])
            else:
                item.update(recipient=share['share_with'], name=share['share_with_displayname'])
            items.append(item)
        return page(items, args)

    def change_share(self, command, path, recipient, permission=None):
        if recipient.casefold() == self.username.casefold():
            raise DriveError('You already have access to your own files.', 'Choose another username with find.')
        current = next((share for share in self.shares(False)
                        if share['path'] == path and share['share_with'] == recipient), None)
        result = {'path': path, 'recipient': recipient}
        if command == 'share':
            if current:
                raise DriveError('Already shared with this user.', 'Check shared_by_me or use permissions to change access.')
            if not any(user['username'] == recipient for user in self.find(recipient)):
                raise DriveError('No matching drive username.', 'Run find with a name and copy the exact username into --to.')
            item_type = self.details(path)['type']
        else:
            if not current:
                raise DriveError('No matching outgoing share.', 'Run shared_by_me and check the exact path and username.')
            resource = 'shares/' + str(current['id'])
            if command == 'unshare':
                self.sharing(resource, 'DELETE')
                return {**result, 'shared': False}
            item_type = current['item_type']

        # Editing a folder permits creating, updating and deleting its contents, without resharing.
        mask = 1 if permission == 'read' else (15 if item_type == 'folder' else 3)
        if command == 'share':
            self.sharing('shares', 'POST', path=path, shareType=0, shareWith=recipient, permissions=mask)
        else:
            self.sharing(resource, 'PUT', permissions=mask)
        return {**result, 'shared': True, 'permission': permission}


class CloudParser(argparse.ArgumentParser):
    def error(self, message):
        if message.startswith('the following arguments are required:'):
            reason = 'Missing ' + message.split(': ')[-1] + '.'
        elif 'invalid int value' in message:
            reason = 'Page and limit must be whole numbers.'
        elif 'argument --permission' in message:
            reason = 'Choose read or edit access.'
        else:
            reason = 'Unknown drive command or unexpected arguments.'
        if hasattr(self, 'actions') and sys.argv[1:2]:
            command = self.actions.get(sys.argv[1])
            if command:
                raise DriveError(reason, f'Run {command.prog} --help to see the accepted arguments.')
        raise DriveError(reason, ' '.join(self.format_usage().split()[1:]).replace(' [-h]', ''))


def parser():
    root = CloudParser(prog='scripts/cloud.py', description=__doc__, allow_abbrev=False)
    commands = root.add_subparsers(dest='command', required=True)
    root.actions = commands.choices

    def action(name, description):
        cmd = commands.add_parser(name, help=description, description=description, allow_abbrev=False)
        if name != 'drives':
            cmd.add_argument('--instance', help='Drive name from drives if you have several accounts.')
        return cmd

    action('drives', 'List the drives configured on this device.')
    action('login', 'Reconnect your saved account and resume notifications.')
    action('logout', 'Sign out on this device and pause notifications.')
    for name, description in [('files', 'Browse a folder.'), ('search', 'Search the drive by name.'),
                              ('find', 'Find a person by name or drive username.'),
                              ('shared_with_me', 'Browse files and folders shared with you.'),
                              ('shared_by_me', 'Review who has access to your files and folders.')]:
        cmd = action(name, description)
        if name == 'files':
            cmd.add_argument('path', nargs='?', default='/')
        if name in ('search', 'find'):
            cmd.add_argument('query')
        cmd.add_argument('--page', type=int, default=1)
        cmd.add_argument('--limit', type=int, default=10)

    for name, description in [('mkdir', 'Create a folder.'), ('delete', 'Remove a file or folder.'),
                              ('rename', 'Change the name of a file or folder.'),
                              ('move', 'Move an item into another folder.'), ('copy', 'Copy an item into another folder.'),
                              ('read', 'Preview a UTF-8 text file.'), ('upload', 'Upload a local file.'),
                              ('download', 'Download a file to this device.'), ('share', 'Share with a drive user.'),
                              ('permissions', 'Change access to a shared file or folder.'),
                              ('unshare', 'Revoke access for one user.')]:
        cmd = action(name, description)
        cmd.add_argument('path', help='Local file' if name == 'upload' else 'Absolute drive path')
        if name == 'rename':
            cmd.add_argument('--name', required=True)
        if name in ('move', 'copy'):
            cmd.add_argument('--to', required=True, help='Existing drive folder.')
        if name in ('upload', 'download'):
            cmd.add_argument('--to', default='/' if name == 'upload' else '~/Downloads',
                             help='Destination folder. Defaults to / for upload and ~/Downloads for download.')
            cmd.add_argument('--overwrite', action='store_true', help='Allow replacing an existing file.')
        if name in ('share', 'permissions', 'unshare'):
            cmd.add_argument('--to', required=True, help='Exact username returned by find.')
        if name in ('share', 'permissions'):
            cmd.add_argument('--permission', choices=['read', 'edit'], default='read', required=name == 'permissions')
    return root


def operate(drive, command, args):
    if 'page' in args and (args['page'] < 1 or not 1 <= args['limit'] <= 100):
        raise DriveError('Invalid page or page size.', 'Start with --page 1 and use --limit 1 to 100.')
    if command in ('find', 'search'):
        query = args['query'].strip()
        if not query:
            raise DriveError('The search text is empty.', 'Enter a name or part of a name.')
        if command == 'search':
            return drive.browse('/', query, args)
        return page(drive.find(query), args)
    if command in ('shared_with_me', 'shared_by_me'):
        return drive.list_shares(command == 'shared_with_me', args)
    if command == 'upload':
        return drive.upload(args)

    path = remote_path(args['path'], allow_root=command == 'files')
    if command == 'files':
        return drive.browse(path, None, args)
    if command in ('mkdir', 'delete'):
        method = 'MKCOL' if command == 'mkdir' else 'DELETE'
        with drive.dav(method, path) as response:
            if response.status == 207:
                raise DriveError('Some items could not be removed.', 'Use files to check the remaining contents.')
        return {'path': path, 'created' if command == 'mkdir' else 'deleted': True}
    if command in ('rename', 'move', 'copy'):
        return drive.change_path(command, path, args)
    if command == 'read':
        return drive.read(path)
    if command == 'download':
        return drive.download(path, args)
    return drive.change_share(command, path, args['to'], args.get('permission'))


def run(settings, command, args):
    providers = settings['tool_config']['cloud']
    accounts = settings['persona']['accounts'].get('cloud', {})
    drives = {name: Drive(provider, accounts[name]) for name, provider in providers.items() if name in accounts}

    def signed_out(drive):
        key = sha256(f"{settings['identity']}:{drive.url}:{drive.username}".encode()).hexdigest()
        return Path.home() / '.cache' / 'emuvista-cloud' / key / 'signed-out'

    if command == 'drives':
        return {'drives': [{'instance': name, 'username': drive.username, 'signedIn': not signed_out(drive).exists()}
                           for name, drive in drives.items()]}
    if not drives:
        raise DriveError('No drive account on this device.', 'Check that your resident has a configured drive account.')
    name = args.get('instance') or (next(iter(drives)) if len(drives) == 1 else None)
    if name not in drives:
        raise DriveError('Choose a drive.', 'Add --instance with one of: ' + ', '.join(drives))
    drive = drives[name]
    marker = signed_out(drive)
    if command in ('login', 'logout'):
        if command == 'logout':
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
        else:
            drive.details('/')
            marker.unlink(missing_ok=True)
        return {'instance': name, 'username': drive.username, 'signedIn': command == 'login'}
    if marker.exists():
        raise DriveError('You are signed out of this drive.', f'Run login --instance {name} to reconnect.')
    return {'instance': name, **operate(drive, command, args)}


def main():
    started = monotonic()
    cli = parser()
    try:
        settings = json.loads(CONFIG.read_text())
    except (OSError, ValueError):
        settings = None
    args = {}
    command = sys.argv[1] if sys.argv[1:2] and sys.argv[1] in cli.actions else 'command'
    try:
        args = {k: v for k, v in vars(cli.parse_args()).items() if v is not None}
        command = args.pop('command')
        if settings is None:
            raise DriveError('Drive settings unavailable.', 'Run this Skill on your resident device.')
        result = run(settings, command, args)
    except DriveError as error:
        result = {'error': str(error), 'hint': error.hint}
    except FileExistsError:
        result = {'error': 'The local destination already exists.',
                  'hint': 'Choose another folder or use --overwrite to replace an existing file.'}
    except (URLError, HTTPException, TimeoutError, ConnectionError):
        result = {'error': 'The drive connection was interrupted.',
                  'hint': 'Wait for the drive to reconnect. Check files or shared_by_me before repeating a change.'}
    except OSError:
        result = {'error': 'Cannot access the local file or folder.',
                  'hint': 'Check the device path, permissions and available space.'}
    except (ValueError, KeyError, ElementTree.ParseError):
        result = {'error': 'Unexpected drive response.', 'hint': 'Check drives and try again later.'}

    if settings:
        log_call(settings, command, args, result, started)
    print(json.dumps(result, ensure_ascii=False))
    return int('error' in result)


def log_call(settings, command, args, result, started):
    entry = {'event': 'tool_call', 'source': 'agent', 'tool': 'cloud.' + command,
             'agent': settings['identity'], 'run_id': os.getenv('DSH_EMUVISTA_RUN_ID'),
             'call_id': uuid4().hex, 'timestamp': datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
             'duration_ms': round((monotonic() - started) * 1000), 'arguments': args,
             'result': result, 'status': 'error' if 'error' in result else 'success'}
    if 'error' in result:
        entry['error'] = result['error']
    try:
        with open(settings['framework']['log_path'], 'ab', buffering=0) as log:
            log.write((json.dumps(entry, ensure_ascii=False) + '\n').encode())
    except OSError:
        print('Could not write the drive activity log.', file=sys.stderr)


if __name__ == '__main__':
    raise SystemExit(main())
