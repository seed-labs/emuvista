"""Run the Payment listener with a simulated clock and OAuth endpoint."""

from pathlib import Path
from shutil import copyfile, which
from subprocess import run
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(which('node'), 'Requires Node.js')
class PaymentNotificationTests(unittest.TestCase):
    def test_expiry_and_failed_read(self):
        root = Path(__file__).resolve().parents[2] / 'emuvista'
        with TemporaryDirectory() as temp:
            app = Path(temp) / 'payment'
            app.mkdir()
            copyfile(root / 'services/AgentService/notifications.mjs', app.parent / 'notifications.mjs')
            copyfile(root / 'bundles/PaymentBundle/tools/notifications.mjs', app / 'notifications.mjs')
            run(['node', '--input-type=module'], cwd=temp, text=True, check=True, timeout=10, input=r"""
import assert from 'node:assert/strict';
import {listen} from './payment/notifications.mjs';

let now = 0, logins = 0, failures = 0, scans = 0;
Date.now = () => now;
globalThis.fetch = async (url, options) => {
    if (url.endsWith('/token')) return Response.json({access_token: 't' + ++logins, expires_in: 3600});
    assert.equal(options.headers.Authorization, 'Bearer t' + logins);
    if (url.endsWith('/users/me')) {
        scans++;
        return Response.json({data: {id: 'alice'}});
    }
    if (url.includes('/members?')) {
        if (failures > 0) {
            failures--;
            return new Response(null, {status: 401});
        }
        return Response.json({data: []});
    }
    throw Error('Unexpected request');
};
await listen({providers: {wallet: {url: 'http://wallet'}}, account: {instance: 'wallet'},
    async watch(scan) {
        await scan();
        now = 3599000;
        await scan();
        assert.equal(logins, 1);
        now = 3600000;
        await scan();
        assert.equal(logins, 2);
        failures = 1;
        await scan();
        assert.equal(logins, 3);
        assert.equal(scans, 4);
        failures = 2;
        await assert.rejects(scan(), {status: 401});
        assert.equal(logins, 4);
    }});
""")
