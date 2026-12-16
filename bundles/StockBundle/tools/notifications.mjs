import {request} from 'node:https';

function exchange(provider, path, options) {
    return new Promise((resolve, reject) => {
        const req = request(provider.url + '/api/v1/' + path,
            {ca: provider.certificate, timeout: 15000, ...options}, response => {
                let body = '';
                response.setEncoding('utf8');
                response.on('data', chunk => { body += chunk; });
                response.on('error', reject);
                response.on('end', () => {
                    if (response.statusCode !== 200) {
                        reject(Object.assign(new Error('Exchange returned HTTP ' + response.statusCode),
                            {status: response.statusCode}));
                        return;
                    }
                    try { resolve(JSON.parse(body)); } catch (error) { reject(error); }
                });
            });
        req.on('error', reject);
        req.on('timeout', () => req.destroy(new Error('Exchange timed out')));
        req.end(options.body);
    });
}

export async function changes(previous, feed, send) {
    const next = {};
    for (const order of feed.orders) {
        const key = 'order:' + order.id;
        const version = order.status + ':' + order.filled_quantity;
        next[key] = version;
        if (previous?.[key] === version || !['FILLED', 'PARTIALLY_FILLED', 'CANCELED', 'REJECTED'].includes(order.status)) continue;
        const status = order.status.toLowerCase();
        await send('order_' + status, key + ':' + version,
            order.side + ' ' + order.symbol + ' · ' + status.replaceAll('_', ' ') +
            ' · filled ' + order.filled_quantity + '/' + order.quantity + ' · ' + order.client_order_id);
    }
    for (const item of feed.purchases) {
        const key = 'purchase:' + item.client_order_id;
        next[key] = true;
        if (!previous?.[key]) await send('order_filled', key, 'Bought ' + item.quantity + ' ' + item.symbol);
    }
    for (const item of feed.deposits) {
        const key = 'deposit:' + item.id;
        next[key] = item.status;
        if (previous?.[key] === item.status || !['COMPLETED', 'DECLINED', 'NEEDS_REVIEW'].includes(item.status)) continue;
        const status = item.status.toLowerCase();
        await send('deposit_' + status, key, 'Deposit ' + item.amount + ' ' + item.currency +
            ' · ' + status.replaceAll('_', ' '));
    }
    return next;
}

export async function listen({providers, account, email, watch, signal, registration}) {
    const provider = providers[account.instance] ?? Object.values(providers)[0];
    let token, rejected;
    await watch(async (previous, send) => {
        if (!token) {
            const attempt = registration();
            if (attempt === rejected) return previous;
            try {
                const login = await exchange(provider, 'accounts/login', {
                    method: 'POST', signal, headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({email, password: account.password}),
                });
                token = login.api_key;
            } catch (error) {
                // No account activity exists before registration and verification.
                if ([401, 403].includes(error.status)) {
                    rejected = attempt;
                    return previous ?? {};
                }
                throw error;
            }
        }
        try {
            const feed = await exchange(provider, 'activity', {signal, headers: {Authorization: 'Bearer ' + token}});
            return await changes(previous, feed, previous ? send : async () => {});
        } catch (error) {
            if (error.status === 401) token = undefined;
            throw error;
        }
    }, 20000);
}
