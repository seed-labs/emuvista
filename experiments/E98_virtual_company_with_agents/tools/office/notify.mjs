import {readFile, rename, writeFile} from 'node:fs/promises';
import {join} from 'node:path';
import {setTimeout as pause} from 'node:timers/promises';

const minute = 60_000;

// The AgentService clock and device both use real time. Beijing has a fixed UTC offset.
export function shift(now) {
    const local = new Date(now + 8 * 60 * minute);
    const time = local.getUTCHours() * 60 + local.getUTCMinutes();
    const day = local.toISOString().slice(0, 10);
    if (time >= 540 && time < 720) return day + '-am';
    if (time >= 810 && time < 1080) return day + '-pm';
    return null;
}

export function notice(now, last, pulse) {
    const current = shift(now);
    if (!current) return;
    if (last.shift !== current) return {type: 'shift_started', text: '已到上班时间，请查看工作台和交接记录。'};
    const elapsed = now - last.at;
    if (elapsed >= 5 * minute && pulse.pending > 0 && pulse.revision !== last.revision) {
        return {type: 'desk_changed', text: '工作台有更新，当前待办 ' + pulse.pending + ' 项。'};
    }
    if (elapsed >= 60 * minute) return {type: 'shift_check', text: '请结合岗位安排判断是否有工作需要跟进。'};
}

export async function listen({account, providers, notify, reportError, signal}) {
    if (!account || !/^[a-z0-9_-]+$/.test(account.id) || !account.token || !providers.company?.url) {
        throw new Error('Missing office device configuration');
    }
    const file = join('/var/lib/emuvista-agent/state', 'office-' + account.id + '.json');
    let last;
    try {
        last = JSON.parse(await readFile(file, 'utf8'));
    } catch (error) {
        if (error.code !== 'ENOENT') throw error;
    }
    while (!signal.aborted) {
        try {
            const now = Date.now();
            const current = shift(now);
            let pulse;
            if (current) {
                const response = await fetch(providers.company.url, {
                    method: 'POST', redirect: 'error',
                    headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + account.token},
                    body: JSON.stringify({action: 'pulse'}),
                    signal: AbortSignal.any([signal, AbortSignal.timeout(12_000)]),
                });
                if (!response.ok) throw new Error('Office notification check returned HTTP ' + response.status);
                pulse = await response.json();
            }
            // New DSH sessions already receive device.started. Only deliver changes after that.
            const message = last && notice(now, last, pulse);
            if (message) await notify({source: 'office', ...message});
            if (!last || message) {
                last = {shift: current, at: now, revision: pulse?.revision};
                await writeFile(file + '.tmp', JSON.stringify(last), {mode: 0o600});
                await rename(file + '.tmp', file);
            }
        } catch (error) {
            if (!signal.aborted) reportError(error);
        }
        await pause(3 * minute + Math.random() * minute, undefined, {signal}).catch(error => {
            if (!signal.aborted) throw error;
        });
    }
}
