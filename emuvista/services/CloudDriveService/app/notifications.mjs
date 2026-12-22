import {createHash} from 'node:crypto';
import {existsSync} from 'node:fs';
import {homedir} from 'node:os';
import {join} from 'node:path';
import {basic, json} from '../notifications.mjs';

async function incomingShares(url, headers, previous, send) {
    const {ocs} = await json(url + '/files_sharing/api/v1/shares?shared_with_me=true&format=json', {headers});
    if (![100, 200].includes(ocs.meta.statuscode)) throw new Error('Cannot list incoming shares');
    const shares = {};
    for (const share of ocs.data) {
        const {id, permissions} = share;
        const path = share.file_target || share.path;
        const before = previous?.[id];
        const access = permissions & 2 ? 'can edit' : 'read only';
        shares[id] = {path, permissions, revision: before?.revision ?? 0};
        if (!previous) continue;
        if (!before) {
            const from = share.displayname_owner || share.uid_owner;
            await send('file_shared', id, `${from} shared ${path} with you (${access}).`);
        } else if (before.permissions !== permissions) {
            // Switching back to a previous permission is a new notification.
            const revision = ++shares[id].revision;
            await send('permissions_changed', `${id}:${revision}`, `Permissions changed for ${path} (${access}).`);
        }
    }
    for (const [id, share] of Object.entries(previous ?? {})) {
        if (!shares[id]) await send('share_ended', id, 'No longer shared with you: ' + share.path);
    }
    return shares;
}

// The Activity stream covers both incoming shares and edits by collaborators on our own files.
// Start at the latest event, then read forward without downloading or scanning shared folders.
async function fileActivity(url, headers, since, send) {
    const query = since === undefined ? 'sort=desc&limit=1' : 'sort=asc&since=' + since;
    const response = await fetch(url + '/activity/api/v2/activity/by?format=json&' + query,
        {headers, redirect: 'error', signal: AbortSignal.timeout(15000)});
    if ([204, 304].includes(response.status)) return since ?? 0;
    if (!response.ok) {
        await response.body?.cancel();
        if (response.status === 404) return; // Activity can be disabled independently of file sharing.
        throw new Error('Cannot read cloud activity (HTTP ' + response.status + ')');
    }
    const {ocs} = await response.json();
    let latest = since ?? 0;
    for (const event of ocs.data) {
        latest = Math.max(latest, event.activity_id);
        if (since === undefined || event.activity_id <= since) continue;
        if (event.type === 'file_created' || event.type === 'file_changed') {
            await send(event.type, event.activity_id, event.subject);
        }
    }
    return Math.max(latest, Number(response.headers.get('X-Activity-Last-Given')));
}

export async function listen({providers, account, identity, watch}) {
    const drives = Object.entries(providers).filter(([name]) => account[name]);
    await watch(async (previous, send) => {
        const next = {...previous};
        for (const [name, provider] of drives) {
            const {username, password} = account[name];
            const origin = provider.url.replace(/\/+$/, '');
            const key = createHash('sha256').update(identity + ':' + origin + ':' + username).digest('hex');
            const signedOut = join(homedir(), '.cache', 'emuvista-cloud', key, 'signed-out');
            if (existsSync(signedOut)) continue;
            const before = previous?.[key];
            const url = origin + '/ocs/v2.php/apps';
            const headers = {Authorization: basic(username, password), 'OCS-APIRequest': 'true'};
            const notify = (type, id, text) => {
                if (!existsSync(signedOut)) return send(type, key + ':' + id, drives.length > 1 ? name + ' · ' + text : text);
            };
            const shares = await incomingShares(url, headers, before?.shares, notify);
            const activity = await fileActivity(url, headers, before?.activity, notify);
            if (!existsSync(signedOut)) next[key] = {shares, activity};
        }
        return next;
    });
}
