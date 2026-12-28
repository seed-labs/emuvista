"""Backfill native channel messages in one transaction, without sending new notifications."""
from datetime import datetime
from html import escape
import json
from pathlib import Path

from django.db import transaction
from zerver.actions.create_user import do_create_user
from zerver.actions.streams import bulk_add_subscriptions
from zerver.lib.streams import create_stream_if_needed
from zerver.models import Client, Message, UserMessage, UserProfile

ROOT = Path(__file__).parent


@transaction.atomic
def seed(realm, admin, readers):
    # The client and its messages commit together. A restart preserves edits and read state.
    client, created = Client.objects.get_or_create(name='CZ history 2026-12')
    if not created and Message.objects.filter(realm=realm, sending_client=client).exists():
        return
    authors = {}
    for p in json.loads((ROOT / 'employees.json').read_text()):
        user = UserProfile.objects.filter(realm=realm, delivery_email=p['email']).first()
        if user is None:
            user = do_create_user(p['email'], None, realm, p['lastName'] + p['firstName'],
                                  acting_user=None, enable_marketing_emails=False)
        authors[p['id']] = user
    rows = sorted(json.loads((ROOT / 'messages.json').read_text()), key=lambda r: (r['at'], r['key']))
    channels = {name: create_stream_if_needed(realm, name, acting_user=admin)[0]
                for name in sorted({r['channel'] for r in rows})}
    bulk_add_subscriptions(realm, list(channels.values()), readers, acting_user=admin)
    for start in range(0, len(rows), 250):
        batch = rows[start:start + 250]
        records = []
        for r in batch:
            body = r['body'] + '\n\n' + r['key']
            records.append(Message(realm=realm, sender=authors[r['author']], sending_client=client,
                recipient_id=channels[r['channel']].recipient_id, subject=r['topic'], content=body,
                rendered_content='<p>' + escape(r['body']).replace('\n', '<br>') + '</p><p>' + escape(r['key']) + '</p>',
                date_sent=datetime.fromisoformat(r['at'])))
        Message.objects.bulk_create(records)
        UserMessage.objects.bulk_create([
            UserMessage(user_profile_id=user_id, message=m, flags=UserMessage.flags.read.mask)
            for m in records for user_id in {m.sender_id, *(reader.id for reader in readers)}
        ])
        for m,r in zip(records,batch):
            channel = channels[r['channel']]
            if channel.first_message_id is None:
                channel.first_message_id = m.id
                channel.save(update_fields=['first_message_id'])
