import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {homedir} from 'node:os';
import {join} from 'node:path';

const digest = value => createHash('sha256').update(value).digest('hex');

function readLogin(file) {
    try {
        return JSON.parse(readFileSync(file, 'utf8'));
    } catch (error) {
        if (error.code !== 'ENOENT') throw new Error('Unable to read the chat login.');
    }
}

function sameLogin(a, b) {
    return a.user === b?.user && a.signedIn === b.signedIn && a.token === b.token;
}

function relationship({mode = '', given = '', want = ''}) {
    if (mode.includes('R') && mode.includes('W')) return 'friend';
    if (given.includes('W') && !want.includes('W')) return 'incoming';
    // After a rejected invitation, Tinode leaves the old grant at JA even on a retry.
    // Remember our requested access solely to notice when the peer grants it.
    if (want.includes('W') && !given.includes('W')) return 'requested';
    return 'other';
}

function label(contact) {
    const name = contact.private?.remark || contact.public?.fn;
    const username = contact.public?.username;
    return [name, username && '@' + username].filter(Boolean).join(' ') || 'A chat contact';
}

// Tinode's "me" topic reports changes even when a conversation is closed.
// Only subscribe for an unread preview. Reading a preview never sends a read receipt.
function connect(server, login) {
    const url = new URL('/v0/channels', server.url);
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
    url.searchParams.set('apikey', server.apiKey);
    const socket = new WebSocket(url);
    const contacts = new Map();
    const client = {login, socket, contacts};
    const send = packet => socket.send(JSON.stringify(packet));
    const timeout = setTimeout(() => socket.close(), 15000);
    socket.onclose = () => clearTimeout(timeout);
    socket.onerror = () => { client.error = new Error('Chat connection unavailable.'); };
    socket.onopen = () => send({hi: {id: '1', ver: '0.25', ua: 'EmuVista notifications', lang: 'en'}});
    socket.onmessage = ({data}) => {
        const {ctrl, pres, meta, info, data: message} = JSON.parse(data);
        if (ctrl?.code >= 400) {
            if (ctrl.id === '2' && [401, 403].includes(ctrl.code)) client.expired = true;
            else client.error = new Error('Chat subscription returned ' + ctrl.code);
            socket.close();
            return;
        }
        if (ctrl?.id === '1') {
            send({login: {id: '2', scheme: 'token', secret: login.token}});
        } else if (ctrl?.id === '2') {
            if (ctrl.params.user !== login.user) {
                client.expired = true;
                socket.close();
                return;
            }
            send({sub: {id: '3', topic: 'me', get: {what: 'sub'}}});
        } else if (ctrl?.id === '3') {
            clearTimeout(timeout);
        }
        if (pres?.what === 'gone') contacts.delete(pres.src);
        // An open conversation receives data directly. Refresh remarks and read counts too.
        const peer = contacts.get(message?.topic || message?.from);
        if (['acs', 'upd', 'msg', 'read', 'gone'].includes(pres?.what) || info?.what === 'read'
            || (peer && message.seq > peer.latest)) {
            send({get: {id: '4', topic: 'me', what: 'sub'}});
        }
        for (const sub of meta?.sub ?? []) {
            const topic = sub.topic;
            if (!/^usr[\w-]+$/.test(topic) || topic === login.user) continue;
            const contact = contacts.get(topic) ?? {};
            const relation = relationship(sub.acs ?? {});
            if (relation !== contact.relation) {
                contact.accepted = relation === 'friend' && contact.relation === 'requested';
                contact.relation = relation;
                contact.changed = sub.updated ?? '';
            }
            contact.label = label(sub);
            contact.username = sub.public?.username;
            contact.read = sub.read ?? 0;
            contact.latest = sub.seq ?? 0;
            contacts.set(topic, contact);
            if (relation === 'friend' && sub.seq > contact.read && !contact.subscribed) {
                contact.subscribed = true;
                send({sub: {id: topic, topic, get: {what: 'data', data: {since: contact.read + 1, limit: 1}}}});
            }
        }
        if (peer && message.from !== login.user && message.seq > (peer.preview?.seq ?? 0)) {
            const text = typeof message.content === 'string' ? message.content : message.content?.txt;
            peer.preview = {seq: message.seq, text: text || 'Attachment'};
        }
    };
    return client;
}

export async function listen({providers, identity, watch, signal}) {
    const servers = Object.values(providers).map(provider => {
        const url = provider.url.replace(/\/+$/, '');
        const key = digest(identity + ':' + url);
        return {...provider, url, file: join(homedir(), '.cache', 'emuvista-chat', key, 'login.json')};
    });
    signal.addEventListener('abort', () => {
        for (const server of servers) server.client?.socket.close();
    }, {once: true});
    await watch(async (previous = {}, send) => {
        const next = {...previous};
        for (const server of servers) {
            const login = readLogin(server.file);
            if (server.client && !sameLogin(server.client.login, login)) {
                server.client.socket.close();
                server.client = null;
            }
            if (!login || server.client?.expired) continue;
            if (server.client?.socket.readyState === WebSocket.CLOSED) {
                const {error} = server.client;
                server.client = null;
                if (error) throw error;
            }
            server.client ??= connect(server, login);
            const active = () => sameLogin(login, readLogin(server.file));
            for (const [topic, contact] of server.client.contacts) {
                // Keep separate cursors across account switches without exposing internal IDs.
                const key = digest(server.url + ':' + login.user + ':' + topic).slice(0, 24);
                const before = previous[key];
                const {relation, label, preview, changed} = contact;
                const seq = Math.max(before?.seq ?? 0, contact.read);
                next[key] = {relation, seq};
                if (relation === 'incoming') {
                    next[key].requested = changed;
                    if (before?.requested !== changed && active()) {
                        await send('friend_request', key + ':' + changed, label + ' sent you a friend request.', contact.username);
                    }
                }
                if (relation !== 'friend') continue;
                if ((before?.relation === 'requested' || contact.accepted) && active()) {
                    await send('friend_accepted', key + ':' + changed, label + ' accepted your friend request.', contact.username);
                    contact.accepted = false;
                }
                if (preview?.seq > seq && active()) {
                    const unread = preview.seq - contact.read;
                    await send('private_message', key + ':' + preview.seq,
                        label + ' · ' + unread + ' unread · ' + preview.text, contact.username);
                    next[key].seq = preview.seq;
                }
            }
        }
        return next;
    }, 2000);
}
