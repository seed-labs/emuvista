"""Public site routes must work both in H98 and from loopback."""

from html.parser import HTMLParser
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
with patch.object(sys, 'path', [str(ROOT / 'examples/H01_mini_internet_with_company'), *sys.path]):
    from sites import install_sites


class Node:
    def __init__(self):
        self.files = {}
        self.ports = {}

    def addSoftware(self, _):
        pass

    def appendStartCommand(self, *args, **kwargs):
        pass

    def setFile(self, path, data):
        self.files[path] = data

    def addPort(self, host, port):
        self.ports[port] = host


class Links(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.urls = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.urls.append(dict(attrs)['href'])


class SiteTests(unittest.TestCase):
    def test_website_links_stay_on_one_origin(self):
        web, pay = Node(), Node()
        sites = install_sites(web, pay, 8094, '10.164.20.120')
        self.assertEqual(sites, {'www': web, 'wallet': pay})
        self.assertEqual(web.ports, {80: '127.0.0.1:8094'})
        self.assertFalse(pay.ports)
        pages = {'/', '/alipay/', '/jobs/', '/merchant/', '/partner/', '/open/', '/help/', '/models/'}
        for path in pages:
            page = web.files[f'/srv/company-public{path}index.html']
            self.assertNotIn('wallet.alipay.com', page)
            self.assertNotIn('个人钱包', page)
            links = {url.split('#')[0] for url in Links(page).urls}
            expected = pages | {path + 'console/'} if path in ('/merchant/', '/partner/', '/open/', '/help/') else pages
            self.assertEqual(links, expected, path)

    def test_console_routes_and_cookie_scopes(self):
        web, pay = Node(), Node()
        install_sites(web, pay, None, '10.164.20.120')
        nginx = '/etc/nginx/sites-enabled/default'
        self.assertIn('server_name wallet.alipay.com;', pay.files[nginx])
        self.assertIn('proxy_set_header X-H98-Site personal;', pay.files[nginx])
        self.assertNotIn('X-H98-Site personal', web.files[nginx])
        self.assertNotIn('/wallet', web.files[nginx])
        for path, role in (('merchant', 'store'), ('partner', 'provider'), ('open','developer'), ('help','support')):
            prefix = f'/{path}/console/'
            block = web.files[nginx].split('location ' + prefix + ' {')[1].split('}')[0]
            self.assertIn(f'proxy_set_header X-H98-Site {role};', block)
            self.assertIn(f'proxy_cookie_path / {prefix};', block)
            self.assertNotIn(prefix, pay.files[nginx])

    def test_network_only_example_does_not_offer_wallet_login(self):
        web = Node()
        sites = install_sites(web, None, 8094, None)
        self.assertNotIn('wallet', sites)
        self.assertNotIn('/console/', ''.join(web.files.values()))
