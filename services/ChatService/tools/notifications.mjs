import {basic} from '../notifications.mjs';

// Tinode sends message presence on "me" even for conversations that are not open.
// Read previews without sending a read receipt. Other devices also produce presence events.
export async function listen({providers, account, watch, signal, registration}) {
    const provider = providers[account.instance] ?? Object.values(providers)[0];
    const url = new URL('/v0/channels', provider.url);
    url.protocol = 'ws:';
    url.searchParams.set('apikey', provider.apiKey);
    const secret = basic(account.username, account.password).slice(6);
    let socket, own, failure, rejected;
    const pending = new Map();
    const names = new Map();

    function connect(previous) {
        failure = null;
        const attempt = registration();
        const ws = new WebSocket(url);
        socket = ws;
        const send = packet => ws.send(JSON.stringify(packet));
        const topics = new Set();
        function preview(topic, seq, read = 0) {
            const since = Math.max(previous[topic] ?? 0, read) + 1;
            if (!/^usr[\w-]+$/.test(topic) || topic === own || topics.has(topic)
                || !(seq >= since)) return;
            topics.add(topic);
            send({sub: {id: topic, topic, get: {what: 'desc data', data: {since, limit: 10}}}});
        }
        const timeout = setTimeout(() => ws.close(), 15000);
        ws.onopen = () => send({hi: {id: '1', ver: '0.25', ua: 'EmuVista notifications', lang: 'en'}});
        ws.onmessage = ({data}) => {
            const {ctrl, pres, meta, data: message} = JSON.parse(data);
            if (ctrl?.code >= 400) {
                // A chat account is registered by the resident after the device starts.
                if (ctrl.id === '2' && [401, 403].includes(ctrl.code)) {
                    rejected = attempt;
                } else {
                    failure = new Error('Chat subscription returned ' + ctrl.code);
                }
                ws.close();
            } else if (ctrl?.id === '1') {
                send({login: {id: '2', scheme: 'basic', secret}});
            } else if (ctrl?.id === '2') {
                own = ctrl.params.user;
                send({sub: {id: '3', topic: 'me', get: {what: 'sub'}}});
            } else if (ctrl?.id === '3') {
                clearTimeout(timeout);
            }
            if (meta?.desc?.public?.fn) names.set(meta.topic, meta.desc.public.fn);
            if (message && message.from !== own && topics.has(message.topic)) {
                const text = typeof message.content === 'string' ? message.content : message.content?.txt;
                if (message.seq > (pending.get(message.topic)?.seq ?? 0)) {
                    pending.set(message.topic, {seq: message.seq, text});
                }
            }
            for (const sub of meta?.sub ?? []) {
                names.set(sub.topic, sub.public?.fn || sub.topic);
                if (sub.seq > (sub.read ?? 0)) preview(sub.topic, sub.seq, sub.read);
            }
            if (pres?.what === 'msg' && pres.act !== own) preview(pres.src, pres.seq);
        };
        ws.onerror = () => { failure = new Error('Chat connection unavailable'); };
        ws.onclose = () => {
            clearTimeout(timeout);
            socket = null;
        };
    }

    signal.addEventListener('abort', () => socket?.close(), {once: true});
    let retryAt = 0;
    await watch(async (previous = {}, send) => {
        if (failure) {
            const error = failure;
            failure = null;
            throw error;
        }
        if (!socket && registration() !== rejected && (rejected !== undefined || Date.now() >= retryAt)) {
            rejected = undefined;
            connect(previous);
            retryAt = Date.now() + 30000;
        }
        const next = {...previous};
        for (const [topic, {seq, text}] of pending) {
            if (seq > (previous[topic] ?? 0)) {
                await send('private_message', topic + ':' + seq,
                    (names.get(topic) ?? 'New message') + ' (' + topic + ') · ' + (text || 'Attachment'));
            }
            next[topic] = Math.max(previous[topic] ?? 0, seq);
            if (pending.get(topic)?.seq === seq) pending.delete(topic);
        }
        return next;
    }, 2000);
}
