import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {homedir} from 'node:os';
import {join} from 'node:path';
import {json} from '../notifications.mjs';

const reminderDelay = 15 * 60 * 1000;
const digest = value => createHash('sha256').update(value).digest('hex');

function readLogin(path) {
    try {
        return JSON.parse(readFileSync(path, 'utf8'));
    } catch (error) {
        if (error.code !== 'ENOENT') throw new Error('Unable to read the shop login.');
    }
}

// Query by last modification so a late payment on an old order reaches the first page.
async function updatedOrders(get, role, since = 0) {
    const rows = new Map();
    for (let page = 1; ; page++) {
        const {orders, more} = await get(`${role}?sort=modified&limit=100&page=${page}`);
        for (const row of orders) {
            if (row.modified >= since) rows.set(row.id, row);
        }
        // Include ties across page boundaries. WooCommerce timestamps have second precision.
        if (!more || !orders.length || orders.at(-1).modified < since) break;
    }
    return rows;
}

export async function orderChanges(previous, orders, sales, downloads, now, send, signedIn) {
    const next = {latest: {}, downloads: []};
    const paid = new Set();
    // WooCommerce modification times are wall-clock seconds. Reminders use simulation time.
    const start = Math.floor(Date.parse(signedIn) / 1000);
    for (const [role, rows] of [['orders', orders], ['sales', sales]]) {
        next[role] = {...previous?.[role]};
        next.latest[role] = previous?.latest?.[role] ?? 0;
        for (const row of rows) {
            next.latest[role] = Math.max(next.latest[role], row.modified);
            const seller = role === 'sales';
            const before = previous?.[role][row.id];
            const status = row.status;
            const label = (seller ? 'Sale #' : 'Order #') + row.id + ' · ' +
                (row.amountMinor / 100).toFixed(2) + ' ' + row.currency;
            const entry = {paid: row.paid, status};
            next[role][row.id] = entry;
            if (!seller && !row.paid && status === 'pending') {
                entry.pendingSince = Date.parse(row.created);
                entry.reminded = before?.reminded ?? false;
                const unpaid = !row.paymentStatus || row.paymentStatus === 'unpaid';
                if (unpaid && !entry.reminded && now - entry.pendingSince >= reminderDelay) {
                    await send('awaiting_payment', row.id, label + ' · Payment has not been confirmed. Check the order and your payment receipt.');
                    entry.reminded = true;
                }
            }
            if (!previous && row.modified < start) continue;
            if (seller && !before && !row.paid && ['pending', 'on-hold'].includes(status)) {
                await send('new_order', row.id, label + ' · ' + status);
            }
            if (row.paid && !before?.paid) {
                if (!seller) paid.add(row.id);
                await send(seller ? 'sale_paid' : 'order_paid', row.id, label + ' · payment confirmed.');
            } else if (before?.status !== status && ['cancelled', 'refunded', 'failed'].includes(status)) {
                await send('order_' + status, role + ':' + row.id, label + ' · ' + status);
            }
        }
    }
    for (const item of downloads) {
        const key = item.order + ':' + item.product;
        next.downloads.push(key);
        if (previous ? !previous.downloads.includes(key) : paid.has(Number(item.order))) {
            await send('download_ready', key, 'Order #' + item.order + ' · download available: ' + item.name);
        }
    }
    return next;
}

async function scan(get, previous, clock, send, signedIn) {
    const orders = await updatedOrders(get, 'orders', previous?.latest?.orders);
    const sales = await updatedOrders(get, 'sales', previous?.latest?.sales);
    const now = Date.parse((await json(clock + '/time')).time);
    // Recheck an older payment before reminding the buyer, even on a quiet day.
    for (const [id, entry] of Object.entries(previous?.orders ?? {})) {
        if (entry.reminded || entry.pendingSince === undefined || now - entry.pendingSince < reminderDelay) continue;
        if (!orders.has(Number(id))) orders.set(Number(id), await get('orders/' + id));
    }
    const {downloads} = await get('downloads');
    return orderChanges(previous, orders.values(), sales.values(), downloads, now, send, signedIn);
}

export async function listen({providers, identity, clock, watch}) {
    const shops = Object.values(providers).map(provider => {
        const url = provider.url.replace(/\/+$/, '') + '/wp-json/emuvista/v1';
        const key = digest(identity + ':' + url);
        return {url, file: join(homedir(), '.cache', 'emuvista-shop', key, 'login.json')};
    });
    await watch(async (previous, send) => {
        const next = {};
        for (const shop of shops) {
            const login = readLogin(shop.file);
            if (!login || login.signedIn === shop.expired) continue;
            const scope = digest(shop.url + ':' + login.email).slice(0, 16);
            const cursor = previous?.[scope];
            const prior = cursor?.signedIn === login.signedIn ? cursor : undefined;
            const headers = {Cookie: login.Cookie, 'X-WP-Nonce': login['X-WP-Nonce']};
            const active = () => readLogin(shop.file)?.Cookie === login.Cookie;
            const get = path => {
                if (!active()) throw new Error('Shop login changed.');
                return json(shop.url + '/' + path, {headers});
            };
            const deliver = async (type, id, text) => {
                // Discard in-flight events if the user signed out or switched accounts.
                if (active()) await send(type, scope + ':' + id, text);
            };
            try {
                const state = await scan(get, prior, clock, deliver, login.signedIn);
                if (active()) next[scope] = {signedIn: login.signedIn, ...state};
            } catch (error) {
                if (!active()) continue;
                if (![401, 403].includes(error.status)) throw error;
                shop.expired = login.signedIn;
            }
        }
        return next;
    });
}
