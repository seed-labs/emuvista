import {createHash} from 'node:crypto';
import {json} from '../notifications.mjs';

// The receiver includes the delivery key in the resident's notification.
const eventKey = id => createHash('sha256').update(id).digest('hex').slice(0, 16);

export function paymentsFor(account, transfers, cards, currency) {
    const payments = [];
    for (const {id, attributes, relationships} of transfers) {
        const payer = relationships.payer.data?.id;
        const payee = relationships.payee.data?.id;
        const peer = payer === account ? relationships.payee.data : relationships.payer.data;
        if (attributes.state === 'committed' || attributes.state === 'failed') {
            payments.push({id, payer, payee, amountMinor: attributes.amount, currency,
                created: attributes.created, description: attributes.meta?.description,
                peerGroup: peer?.meta?.href?.match(/\/([\w-]+)\/accounts\//)?.[1],
                status: attributes.state === 'committed' ? 'completed' : 'failed'});
        }
    }
    for (const p of cards) {
        // Reconciliation may still be pending after the bank confirmed the debit.
        const debited = p.status === 'bank_debited' || (p.status === 'needs_review' && p.bankTransactionId);
        payments.push(debited ? {...p, status: 'debited'} : p);
    }
    return payments.filter(p => p.payer !== p.payee && (
        (p.status === 'completed' && (p.payer === account || p.payee === account)) ||
        (p.payer === account && ['failed', 'debited'].includes(p.status))));
}

async function memberships(get) {
    const {data: user} = await get(':2028/users/me');
    const wallets = [];
    let offset = 0;
    for (;;) {
        const query = new URLSearchParams({include: 'group,account', 'page[size]': 200, 'page[after]': offset});
        const page = await get(`:2028/users/${user.id}/members?${query}`);
        const groups = new Map((page.included ?? []).filter(r => r.type === 'groups').map(r => [r.id, r.attributes.code]));
        for (const member of page.data) {
            const own = member.relationships.account?.data?.id;
            if (!own || member.attributes.status !== 'active') continue;
            const group = groups.get(member.relationships.group.data.id);
            const {data} = await get(`:2025/${group}/currency`);
            wallets.push({own, group, currency: data.attributes.symbol, scale: data.attributes.scale});
        }
        if (!page.links?.next || !page.data.length) return wallets;
        offset += page.data.length;
    }
}

async function paymentNotice(get, send, {own, group, scale}, p) {
    const incoming = p.payee === own;
    const peer = incoming ? p.payer : p.payee;
    let name = incoming ? undefined : p.payeeName;
    if (!name && peer) {
        // A private or unavailable profile must not suppress a receipt.
        const members = await get(`:2028/${p.peerGroup ?? group}/members?filter%5Baccount%5D=${encodeURIComponent(peer)}`)
            .catch(() => null);
        name = members?.data?.find(m => m.relationships?.account?.data?.id === peer)?.attributes.name;
    }
    const party = name ? (incoming ? ' from ' : ' to ') + name.slice(0, 48) : '';
    const amount = (p.amountMinor / 10 ** scale).toFixed(scale) + ' ' + p.currency;
    let type = incoming ? 'money_received' : 'payment_sent';
    let text = (incoming ? 'Received ' : 'Paid ') + amount + party + '.';
    if (p.status === 'debited') {
        type = 'payment_debited';
        text = `Bank debited ${amount} for a payment${party}. Awaiting credit. Do not pay again.`;
    } else if (p.status === 'failed') {
        type = 'payment_failed';
        text = `Payment of ${amount}${party} failed.`;
    }
    const note = typeof p.description === 'string' ? p.description.slice(0, 64) : '';
    const created = p.created?.replace('T', ' ').replace(/(\.\d+)?Z$/, ' UTC');
    const details = [text, !incoming && p.bank, created, note, 'Check scripts/payment.py transactions.'];
    await send(type, eventKey(p.id), details.filter(Boolean).join(' · '));
}

async function scanWallet(get, wallet, previous, send) {
    const {own, group, currency} = wallet;
    const base = ':2025/' + group;
    const {data} = await get(base + '/transfers?filter%5Baccount%5D=' + own + '&sort=-created');
    const {payments} = await get(base + '/bank/payments');
    const {sources} = await get(base + '/bank/sources');
    const receipts = paymentsFor(own, data, payments, currency);
    const statuses = Object.fromEntries(receipts.map(p => [p.id, p.status]));
    const cards = Object.fromEntries(sources.map(s => [eventKey(s.id), s.label + ' ending in ' + s.maskedCard]));
    if (previous?.statuses) {
        for (const p of receipts.reverse()) {
            if (previous.statuses[p.id] !== p.status) await paymentNotice(get, send, wallet, p);
        }
        for (const [id, label] of Object.entries(cards)) {
            if (!previous.cards[id]) await send('card_linked', id, 'Linked card ' + label);
        }
        for (const [id, label] of Object.entries(previous.cards)) {
            if (!cards[id]) await send('card_unlinked', id, 'Unlinked card ' + label);
        }
    }
    return {statuses, cards};
}

// Background notifications follow the resident's account independently of interactive sign-in.
export async function listen({providers, account, watch}) {
    const provider = providers[account.instance] ?? Object.values(providers)[0];
    let token, expires = 0;
    async function login() {
        const body = new URLSearchParams({grant_type: 'password', client_id: 'komunitin-app',
            username: account.email, password: account.password, scope: 'email social:read accounting:read accounting:write'});
        const session = await json(provider.url + ':2026/token', {method: 'POST', body});
        token = session.access_token;
        expires = Date.now() + session.expires_in * 1000;
    }

    // Renew at the start of a poll. If a token expires mid-scan, retry only that read.
    async function get(path) {
        const read = () => json(provider.url + path, {headers: {Authorization: 'Bearer ' + token}});
        try {
            return await read();
        } catch (error) {
            if (error.status !== 401) throw error;
            await login();
            return read();
        }
    }

    await watch(async (previous, send) => {
        if (Date.now() >= expires) await login();
        const next = {};
        for (const wallet of await memberships(get)) {
            next[wallet.own] = await scanWallet(get, wallet, previous?.[wallet.own], send);
        }
        return next;
    }, 20000);
}
