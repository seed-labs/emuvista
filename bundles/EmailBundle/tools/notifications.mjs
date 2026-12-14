import { setTimeout as pause } from 'node:timers/promises';

export async function listen({account, providers, notify, reportError, signal}) {
    if (!account) return;

    const domain = account.email.split('@').at(-1).toLowerCase();
    const instance = account.instance ?? Object.keys(providers).find(name =>
        providers[name].domains.includes(domain));
    const provider = providers[instance];
    if (!provider) throw new Error('No email provider matches the resident mailbox');
    const mailbox = {...provider, ...account};
    const {ImapFlow} = await import('imapflow');

    while (!signal.aborted) {
        const client = new ImapFlow({host: mailbox.hostname, port: mailbox.imapPort ?? 143,
            secure: false, doSTARTTLS: false, auth: {user: account.email, pass: account.password},
            autoIdleDelay: 250, logger: false});
        const closed = new Promise(resolve => client.once('close', resolve));
        const close = () => client.close();
        signal.addEventListener('abort', close, {once: true});
        client.on('error', close);
        client.on('exists', ({path, count, prevCount}) => {
            if (path !== 'INBOX' || count <= prevCount || signal.aborted) return;
            void notify({source: instance, type: 'new_mail', text: 'New mail arrived in your inbox.'})
                .catch(reportError);
        });
        try {
            await client.connect();
            await client.mailboxOpen('INBOX', {readOnly: true});
            await closed;
        } catch (error) {
            reportError(error);
        } finally {
            signal.removeEventListener('abort', close);
            client.close();
        }
        await pause(10000, undefined, {signal}).catch(error => {
            if (!signal.aborted) throw error;
        });
    }
}
