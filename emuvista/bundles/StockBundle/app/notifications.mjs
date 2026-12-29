import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {request} from 'node:https';
import {join} from 'node:path';

const digest = value => createHash('sha256').update(value).digest('hex');

function read(file) {
    try {
        return JSON.parse(readFileSync(file, 'utf8'));
    } catch (error) {
        if (error.code !== 'ENOENT') throw new Error('Cannot read stock account settings.');
    }
}

function exchange(provider, path, signal, token) {
    const headers = token ? {Authorization: 'Bearer ' + token} : {};
    return new Promise((resolve, reject) => {
        const req = request(provider.url + '/api/v1/' + path,
            {ca: provider.certificate, headers, signal, timeout: 15000}, response => {
                if (response.statusCode !== 200) {
                    response.resume();
                    reject(Object.assign(new Error('Exchange returned HTTP ' + response.statusCode),
                        {status: response.statusCode}));
                    return;
                }
                let body = '';
                response.setEncoding('utf8');
                response.on('data', chunk => { body += chunk; });
                response.on('error', reject);
                response.on('end', () => {
                    try { resolve(JSON.parse(body)); } catch { reject(new Error('Invalid exchange response.')); }
                });
            });
        req.on('error', reject);
        req.on('timeout', () => req.destroy(new Error('Exchange timed out')));
        req.end();
    });
}

// Use the sign-in time even on the first poll so an immediate fill is not missed.
export async function changes(previous, feed, since, send) {
    const next = {};
    const start = Date.parse(since);
    const recent = time => Date.parse(time) >= start;
    for (const order of feed.orders) {
        const key = 'order:' + order.number;
        const last = previous?.[key];
        next[key] = {status: order.status, filled: order.filled_quantity, rejected: order.cancel_rejected_at};
        const label = 'Order #' + order.number + ' · ' + order.side + ' ' + order.symbol;
        const state = order.status.toLowerCase().replaceAll('_', ' ');
        const fill = 'filled ' + order.filled_quantity + '/' + order.quantity +
            (order.average_fill_price == null ? '' : ' at an average of ' + order.average_fill_price + ' USD');
        if (recent(order.cancel_rejected_at) && last?.rejected !== order.cancel_rejected_at) {
            await send('cancel_rejected', key + ':' + order.cancel_rejected_at,
                label + ' · cancellation rejected · ' + state + ' · ' + fill);
            if (order.cancel_rejected_at === order.updated_at) continue;
        }
        if (!recent(order.updated_at) || (last?.status === order.status && last.filled === order.filled_quantity)) continue;
        // A trade can still execute while the exchange is handling a cancellation.
        const partial = order.status === 'CANCEL_PENDING' && order.filled_quantity > (last?.filled ?? 0);
        const status = partial ? 'PARTIALLY_FILLED' : order.status;
        if (['FILLED', 'PARTIALLY_FILLED', 'CANCELED', 'REJECTED'].includes(status)) {
            await send('order_' + status.toLowerCase(), key + ':' + order.filled_quantity,
                label + ' · ' + state + ' · ' + fill + ' · limit ' + order.limit_price + ' USD');
        }
    }
    for (const item of feed.purchases) {
        const key = 'purchase:' + item.number;
        next[key] = true;
        if (previous?.[key] || !recent(item.created_at)) continue;
        await send('order_filled', key, 'Order #' + item.number + ' · bought ' + item.quantity + ' ' +
            item.symbol + ' at ' + item.unit_price + ' USD · total ' + item.total + ' USD');
    }
    for (const item of feed.transfers) {
        const key = item.direction + ':' + item.number;
        next[key] = item.status;
        if (previous?.[key] === item.status || !recent(item.updated_at)) continue;
        const status = item.status.toLowerCase();
        const label = item.direction === 'DEPOSIT' ? 'Deposit' : 'Withdrawal';
        await send(label.toLowerCase() + '_' + status, key + ':' + status, label + ' #' + item.number +
            ' · ' + item.amount + ' ' + item.currency + ' · ' + status.replaceAll('_', ' '));
    }
    return next;
}

// Do not infer a crossing from an initial price, a changed threshold, or a switch of price source.
export async function alerts(previous, watchlist, quote, send) {
    const next = {};
    for (const [symbol, {above, below}] of Object.entries(watchlist)) {
        if (!above && !below) continue;
        let result;
        try {
            result = await quote(symbol);
        } catch (error) {
            if (error.status === 404) continue; // A previously watched symbol may be delisted.
            throw error;
        }
        const {virtual_quote, quote: external} = result;
        const local = virtual_quote.last_trade_price != null;
        const market = local ? virtual_quote : external;
        if (!local && market.trade_status !== 'live') {
            if (previous?.[symbol]) next[symbol] = previous[symbol];
            continue;
        }
        const price = Number(market.last_trade_price);
        const before = previous?.[symbol];
        next[symbol] = {above, below, price, local};
        if (before?.local !== local) continue;
        for (const [direction, target] of Object.entries({above, below})) {
            if (!target || before[direction] !== target) continue;
            const crossed = direction === 'above' ? before.price < target && price >= target :
                before.price > target && price <= target;
            if (crossed) {
                await send('price_' + direction, [symbol, target, market.last_trade_at].join(':'),
                    symbol + ' reached ' + price + ' USD · ' + direction + ' alert at ' + target +
                    ' USD · ' + (local ? 'local market' : 'external reference'));
            }
        }
    }
    return next;
}

export async function listen({providers, identity, directory: state, watch, signal}) {
    const exchanges = Object.entries(providers);
    await watch(async (previous = {}, send) => {
        const next = {};
        for (const [name, provider] of exchanges) {
            const directory = join(state, 'stock', digest(identity + ':' + provider.url));
            const file = join(directory, 'session.json');
            const login = read(file);
            if (!login) continue;
            const key = digest(provider.url + ':' + login.account_id + ':' + login.since).slice(0, 24);
            const before = previous[key];
            const active = () => read(file)?.token === login.token;
            const notify = (type, id, text) => {
                if (active()) return send(type, key + ':' + id, exchanges.length > 1 ? name + ' · ' + text : text);
            };
            let feed;
            try {
                feed = await exchange(provider, 'activity', signal, login.token);
            } catch (error) {
                if (error.status === 401) continue;
                throw error;
            }
            if (!active()) continue;
            const activity = await changes(before?.activity, feed, login.since, notify);
            const watchlist = read(join(directory, login.account_id + '.json'))?.watchlist ?? {};
            const prices = await alerts(before?.prices, watchlist,
                symbol => exchange(provider, 'market/' + encodeURIComponent(symbol), signal), notify);
            if (active()) next[key] = {activity, prices};
        }
        return next;
    }, 20000);
}
