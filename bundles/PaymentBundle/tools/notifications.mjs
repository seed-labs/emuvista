import {json} from '../notifications.mjs';

export function paymentsFor(account, transfers, cards, currency) {
    const payments = [];
    for (const {id, attributes, relationships} of transfers) {
        const payer = relationships.payer.data?.id;
        const payee = relationships.payee.data?.id;
        if (attributes.state === 'committed' || attributes.state === 'failed') {
            payments.push({id, payer, payee, amountMinor: attributes.amount, currency,
                status: attributes.state === 'committed' ? 'completed' : 'failed'});
        }
    }
    return [...payments, ...cards].filter(p => p.payer !== p.payee &&
        (p.payer === account || p.payee === account) &&
        (p.status === 'completed' || (p.status === 'failed' && p.payer === account)));
}

export async function listen({providers, account, email, watch}) {
    const provider = providers[account.instance] ?? Object.values(providers)[0];
    const wallets = provider.wallets[account.group];
    const own = wallets[email];
    if (!own) return;
    const names = new Map(Object.entries(wallets).map(([name, id]) => [id, name]));
    const base = provider.url + ':2025/' + account.group;
    let token;
    async function get(path) {
        if (!token) {
            const body = new URLSearchParams({grant_type: 'password', client_id: 'komunitin-app',
                username: email, password: account.password, scope: 'email accounting:read accounting:write'});
            token = (await json(provider.url + ':2026/token', {method: 'POST', body})).access_token;
        }
        try {
            return await json(base + path, {headers: {Authorization: 'Bearer ' + token}});
        } catch (error) {
            if (error.status === 401) token = undefined;
            throw error;
        }
    }

    await watch(async (previous, send) => {
        const {data} = await get('/transfers?filter%5Baccount%5D=' + own + '&sort=-created');
        const {payments} = await get('/bank/payments');
        const {sources} = await get('/bank/sources');
        const receipts = paymentsFor(own, data, payments, provider.currencies[account.group]);
        const cards = Object.fromEntries(sources.map(s => [s.id, s.bank + ' ' + s.maskedCard]));
        if (previous) {
            for (const p of receipts.reverse()) {
                if (previous.ids.includes(p.id)) continue;
                const incoming = p.payee === own;
                const peer = names.get(incoming ? p.payer : p.payee);
                const amount = (p.amountMinor / 100).toFixed(2) + ' ' + p.currency;
                const type = p.status === 'failed' ? 'payment_failed' : incoming ? 'money_received' : 'payment_sent';
                const title = p.status === 'failed' ? 'Payment failed' : incoming ? 'Received' : 'Paid';
                const party = peer ? (incoming ? ' from ' : ' to ') + peer : '';
                await send(type, p.id, title + ' ' + amount + party + '. Receipt ' + p.id);
            }
            for (const [id, label] of Object.entries(cards)) {
                if (!previous.cards[id]) await send('card_linked', id, 'Linked card ' + label);
            }
            for (const [id, label] of Object.entries(previous.cards)) {
                if (!cards[id]) await send('card_unlinked', id, 'Unlinked card ' + label);
            }
        }
        return {ids: receipts.map(p => p.id), cards};
    }, 20000);
}
