import { setTimeout as pause } from 'node:timers/promises';

// Mentions (including replies) and new followers wake the resident. Likes and
// boosts wait until the resident reads its social notifications.
const MESSAGES = {
    mention: account => `${account} mentioned you or replied to you on the social network.`,
    follow: account => `${account} started following you on the social network.`,
};

// Mastodon's streaming API sends the account's notifications as server-sent events.
export async function listen({account, providers, notify, reportError, signal}) {
    if (!account?.token) return;

    const instance = account.instance ?? Object.keys(providers)[0];
    const provider = providers[instance];
    if (!provider) throw new Error('No social network matches the resident account');
    const url = provider.url.replace(/\/+$/, '') + '/api/v1/streaming/user/notification';

    for (let delay = 10000; !signal.aborted; delay = Math.min(delay * 2, 120000)) {
        try {
            const response = await fetch(url, {signal, headers: {
                Authorization: 'Bearer ' + account.token, Accept: 'text/event-stream'}});
            if (!response.ok) throw new Error('Social network streaming returned HTTP ' + response.status);
            // Reconnect soon after an established stream ends, and back off while it fails.
            delay = 5000;
            for await (const {event, data} of events(response.body)) {
                if (event === 'notification') deliver(data, instance, notify, reportError);
            }
        } catch (error) {
            // fetch reports network failures as "fetch failed" with the reason as its cause.
            const cause = error.cause?.code ?? error.cause?.message;
            if (!signal.aborted) reportError(cause ? new Error(`${error.message}: ${cause}`) : error);
        }
        await pause(delay, undefined, {signal}).catch(error => {
            if (!signal.aborted) throw error;
        });
    }
}

function deliver(data, source, notify, reportError) {
    let notification;
    try {
        notification = JSON.parse(data);
    } catch {
        return;
    }
    const message = MESSAGES[notification?.type];
    const handle = notification?.account?.acct;
    if (!message || !handle) return;
    void notify({source, type: notification.type, text: message('@' + handle), person: '@' + handle,
        event_id: String(notification.id)})
        .catch(reportError);
}

async function* events(body) {
    let buffer = '';
    for await (const chunk of body.pipeThrough(new TextDecoderStream())) {
        buffer += chunk;
        let end;
        while ((end = buffer.indexOf('\n\n')) >= 0) {
            const lines = buffer.slice(0, end).split('\n');
            buffer = buffer.slice(end + 2);
            let event = 'message';
            const data = [];
            for (const line of lines) {
                // Lines starting with a colon are comments, such as Mastodon's heartbeat.
                if (!line || line.startsWith(':')) continue;
                const colon = line.indexOf(':');
                const field = colon < 0 ? line : line.slice(0, colon);
                const value = colon < 0 ? '' : line.slice(colon + 1).replace(/^ /, '');
                if (field === 'event') event = value;
                else if (field === 'data') data.push(value);
            }
            if (data.length) yield {event, data: data.join('\n')};
        }
    }
}
