import {basic, json} from '../notifications.mjs';

export async function listen({providers, account, watch}) {
    await watch(async (previous, send) => {
        const shares = {};
        for (const [name, provider] of Object.entries(providers)) {
            const owner = account[name];
            if (!owner) continue;
            const {ocs} = await json(provider.url +
                '/ocs/v2.php/apps/files_sharing/api/v1/shares?shared_with_me=true&format=json',
                {headers: {Authorization: basic(owner.username, owner.password), 'OCS-APIRequest': 'true'}});
            if (![100, 200].includes(ocs.meta.statuscode)) throw new Error('Cannot list incoming shares');
            for (const share of ocs.data) {
                const key = name + ':' + share.id;
                const path = share.file_target || share.path;
                shares[key] = {path, permissions: share.permissions};
                if (!previous) continue;
                if (!previous[key]) {
                    const from = share.displayname_owner || share.uid_owner;
                    await send('file_shared', key, from + ' shared ' + path + ' with you.');
                } else if (previous[key].permissions !== share.permissions) {
                    await send('permissions_changed', key + ':' + share.permissions, 'Permissions changed for ' + path);
                }
            }
        }
        for (const [key, share] of Object.entries(previous ?? {})) {
            if (!shares[key]) await send('share_ended', key, 'No longer shared with you: ' + share.path);
        }
        return shares;
    });
}
