import {ImapFlow} from 'imapflow';
import {simpleParser} from 'mailparser';

export async function listen({account, providers, watch, signal}) {
    const domain = account.email.split('@').at(-1).toLowerCase();
    const instance = account.instance ?? Object.keys(providers).find(name =>
        providers[name].domains.includes(domain));
    const mailbox = providers[instance];
    if (!mailbox) throw new Error('No email provider matches the resident mailbox');

    let client, changed = false;
    signal.addEventListener('abort', () => client?.close(), {once: true});
    await watch(async (previous, send) => {
        if (!client?.usable) {
            client?.close();
            const connection = new ImapFlow({host: mailbox.hostname, port: mailbox.imapPort ?? 143,
                secure: false, doSTARTTLS: false, auth: {user: account.email, pass: account.password},
                autoIdleDelay: 250, logger: false});
            client = connection;
            connection.on('error', () => connection.close());
            connection.on('exists', () => { changed = true; });
            await connection.connect();
            await connection.mailboxOpen('INBOX', {readOnly: true});
            changed = true;
        }
        if (!changed) return previous;
        const validity = String(client.mailbox.uidValidity);
        if (previous?.validity !== validity) {
            changed = false;
            return {validity, uid: client.mailbox.uidNext - 1};
        }
        changed = false;
        let uid = previous.uid;
        try {
            // Fetch by UID after reconnect as well as on IDLE. A self-addressed message is ordinary mail.
            for await (const message of client.fetch((uid + 1) + ':*',
                {uid: true, envelope: true, source: {maxLength: 32768}}, {uid: true})) {
                if (message.uid <= previous.uid) continue;
                const envelope = message.envelope;
                const sender = envelope.from?.[0]?.address || 'Unknown sender';
                const subject = envelope.subject || '(no subject)';
                const mail = await simpleParser(message.source, {skipImageLinks: true});
                const body = (mail.text ?? '').replace(/\s+/g, ' ').trim();
                const sensitive = /verification|one.time|security code|passcode|password|\botp\b|验证码|动态码/i.test(subject + ' ' + body);
                const text = sensitive ? sender + ' · Account verification message' :
                    sender + ' · ' + subject + ' · ' + body.slice(0, 140);
                const type = envelope.inReplyTo ? 'mail_reply' :
                    /^(mailer-daemon|postmaster)@/i.test(sender) ? 'delivery_report' : 'new_mail';
                await send(type, instance + ':' + validity + ':' + message.uid,
                    'Inbox #' + message.uid + ' · ' + text, envelope.from?.[0]?.address);
                uid = Math.max(uid, message.uid);
            }
            return {validity, uid};
        } catch (error) {
            changed = true;
            throw error;
        }
    }, 1500);
}
