"""HTTP client helpers shared by service-owned tools."""
import base64
from http.cookiejar import CookieJar
import json
import urllib.error
import urllib.parse
import urllib.request


def client(config):
    return urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                       urllib.request.HTTPCookieProcessor(CookieJar()))


class ServiceHTTPError(RuntimeError):
    def __init__(self, status, details=None):
        super().__init__(f'Service returned HTTP {status}')
        self.status = status
        self.details = details


def request(config, path='', method='GET', body=None, headers=None, opener=None, form=False,
            read_error=False):
    url = config['url'].rstrip('/') + path
    headers = dict(headers or {})
    if body is not None:
        if form:
            body = urllib.parse.urlencode(body).encode()
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
        else:
            body = json.dumps(body).encode()
            headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with (opener or client(config)).open(req, timeout=config.get('timeout', 15)) as response:
            raw = response.read(1048576)
            try:
                return json.loads(raw)
            except (ValueError, UnicodeError):
                return raw.decode(errors='replace')
    except urllib.error.HTTPError as error:
        details = None
        with error:
            if read_error:
                try:
                    details = json.loads(error.read(16384))
                except (ValueError, OSError):
                    pass
        raise ServiceHTTPError(error.code, details) from None


def basic(username, password):
    return 'Basic ' + base64.b64encode((username + ':' + password).encode()).decode()
