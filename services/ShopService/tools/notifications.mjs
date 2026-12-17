import {basic, json} from '../notifications.mjs';

const reminderDelay = 15 * 60 * 1000;

export async function orderChanges(previous, orders, sales, downloads, now, send) {
    const next = {orders: {}, sales: {}, downloads: []};
    for (const [role, rows] of [['orders', orders], ['sales', sales]]) {
        for (const row of rows) {
            const seller = role === 'sales';
            const before = previous?.[role][row.id];
            const status = row.status;
            const label = (seller ? 'Sale #' : 'Order #') + row.id + ' · ' +
                (row.amountMinor / 100).toFixed(2) + ' ' + row.currency;
            const entry = {paid: row.paid, status};
            next[role][row.id] = entry;
            if (!seller && !row.paid && status === 'pending') {
                entry.pendingSince = before?.pendingSince ?? now;
                entry.reminded = before?.reminded ?? false;
                if (!entry.reminded && now - entry.pendingSince >= reminderDelay) {
                    await send('awaiting_payment', row.id, label + ' · Payment has not been confirmed. Check the order and your payment receipt.');
                    entry.reminded = true;
                }
            }
            if (!previous) continue;
            if (seller && !before && !row.paid) await send('new_order', row.id, label + ' · ' + status);
            if (row.paid && !before?.paid) {
                await send(seller ? 'sale_paid' : 'order_paid', row.id, label + ' · payment confirmed.');
            } else if (before && before.status !== status && ['cancelled', 'refunded', 'failed'].includes(status)) {
                await send('order_' + status, role + ':' + row.id, label + ' · ' + status);
            }
        }
    }
    for (const item of downloads) {
        const key = item.order + ':' + item.product;
        next.downloads.push(key);
        if (previous && !previous.downloads.includes(key)) {
            await send('download_ready', key, 'Order #' + item.order + ' · download available: ' + item.name);
        }
    }
    return next;
}

export async function listen({providers, account, email, clock, watch}) {
    const provider = providers[account.instance] ?? Object.values(providers)[0];
    const headers = {Authorization: basic(email, account.password)};
    const get = path => json(provider.url + '/wp-json/emuvista/v1/' + path, {headers});
    await watch(async (previous, send) => {
        const {orders} = await get('orders');
        const {orders: sales} = await get('sales');
        const {downloads} = await get('downloads');
        const now = Date.parse((await json(clock + '/time')).time);
        return orderChanges(previous, orders, sales, downloads, now, send);
    });
}
