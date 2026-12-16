// Device-local state for service receivers. Store cursors, never message bodies or credentials.
import {existsSync, readFileSync, renameSync, statSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {setTimeout as pause} from 'node:timers/promises';

export function receiver({source, directory, signal, notify, reportError}) {
    const file = join(directory, 'notifications-' + source + '.json');
    // Chat and stock accounts are opened by residents, sometimes long after the device starts.
    const registration = () => statSync(join(directory, source + '.ready'), {throwIfNoEntry: false})?.mtimeMs ?? 0;
    let state = existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : {};
    function save(next) {
        if (JSON.stringify(state) === JSON.stringify(next)) return;
        writeFileSync(file + '.tmp', JSON.stringify(next), {mode: 0o600});
        renameSync(file + '.tmp', file);
        state = next;
    }

    // Initial snapshots establish a baseline. Retry failed deliveries before advancing the cursor.
    async function watch(scan, interval = 30000) {
        let delay = interval;
        while (!signal.aborted) {
            try {
                const next = await scan(state.cursor, async (type, id, text) => {
                    const event_id = [source, type, id].join(':');
                    const sent = state.sent ?? [];
                    if (sent.includes(event_id)) return;
                    await notify({source, type, text, event_id});
                    save({...state, sent: [...sent.slice(-255), event_id]});
                });
                save({...state, cursor: next});
                delay = interval;
            } catch (error) {
                if (signal.aborted) break;
                if (delay === interval) reportError(error);
                delay = Math.min(300000, delay * 2);
            }
            await pause(delay, undefined, {signal}).catch(() => {});
        }
    }
    return {watch, signal, registration};
}

export function basic(name, password) {
    return 'Basic ' + Buffer.from(name + ':' + password).toString('base64');
}

export async function json(url, options = {}) {
    const response = await fetch(url, {signal: AbortSignal.timeout(15000), redirect: 'error', ...options});
    if (!response.ok) {
        await response.body?.cancel();
        throw Object.assign(new Error('Service returned HTTP ' + response.status), {status: response.status});
    }
    return response.json();
}
