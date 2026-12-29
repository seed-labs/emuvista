"""Handle one injected request in the H98 Zulip manage.py shell."""

import json
import re

# The host can import and inspect this adapter without a Django installation.
# The native shell supplies the validated request through applications.run_native.
request = globals().get('request')
if request is not None:
    from django.db import connection, transaction
    from zerver.actions.message_send import (
        do_send_messages,
        internal_prep_stream_message,
    )
    from zerver.actions.streams import bulk_add_subscriptions
    from zerver.lib.streams import create_stream_if_needed
    from zerver.models import (
        CustomProfileField,
        CustomProfileFieldValue,
        Message,
        Realm,
        Stream,
        Subscription,
    )

COMPANY = '杭州澄栈数智服务有限公司'
CHANNEL = '澄栈实验室'
STAFF = {'CZ0001': '林若宁', 'CZ0018': '宋嘉怡'}
TOPIC = r'^(?:ops-[a-z0-9-]{1,48}|H98-[a-z0-9-]{1,56})$'
OPERATIONS_TOPIC = r'^(?:(?:日切复核|值班核对) [a-z0-9-]{1,50}|值班复核提醒 2610-[a-f0-9]{6})$'
TEXT = r'[\u3400-\u9fffA-Za-z0-9 ，。！？；：、（）【】《》“”‘’…·—,.!?;:()/%+\-]+'


# Separate private room with only synthetic staff. The V0.5 poller cannot see this room.
if request is not None and request.get('room') == 'operations':
    CHANNEL = '技术运维交接'
    STAFF = {'CZ0028': '赵宇辰', 'CZ0029': '张晨曦', 'CZ0018': '宋嘉怡'}
    TOPIC = OPERATIONS_TOPIC
    if request.get('op') == 'read':
        # Frozen alert receipts can still be audited. Never send on a raw run topic.
        TOPIC = rf'(?:{TOPIC}|^归档告警 [a-z0-9-]{{1,32}}$)'
    if request.get('op') not in ('read', 'send'):
        raise ValueError('Unexpected operations action')


def check_text(body):
    if (
        not isinstance(body, str)
        or not 1 <= len(body) <= 1000
        or body != body.strip()
        or not re.fullmatch(TEXT, body)
        or '://' in body
        or '//' in body
        or re.search(r'[A-Za-z0-9-]\.[A-Za-z]', body)
    ):
        raise ValueError('Expected a single plain text line without links or mentions')


def employees(realm):
    field = CustomProfileField.objects.get(realm=realm, name='Employee ID')
    records = CustomProfileFieldValue.objects.filter(field=field).select_related('user_profile')
    users = {}
    for code, name in STAFF.items():
        user = records.get(value=code).user_profile
        if (
            user.realm_id != realm.id
            or user.full_name != name
            or user.is_bot
            or not user.is_active
            or user.delivery_email.casefold() != code.lower() + '@chengzhan.example'
        ):
            raise ValueError(f'Unexpected H98 employee {code}')
        users[code] = user
    return users


def private_channel(realm, users, create):
    owner = users.get('CZ0001') or users['CZ0028']
    if create:
        stream, created = create_stream_if_needed(
            realm, CHANNEL, invite_only=True, history_public_to_subscribers=False, acting_user=owner
        )
        if created:
            bulk_add_subscriptions(realm, [stream], users.values(), acting_user=owner)
        stream = Stream.objects.select_for_update().get(id=stream.id)
    else:
        stream = Stream.objects.filter(realm=realm, name=CHANNEL).first()
        if stream is None:
            return None
    if (
        stream.deactivated
        or not stream.invite_only
        or stream.is_web_public
        or stream.history_public_to_subscribers
        or stream.creator_id != owner.id
    ):
        raise ValueError('Unexpected H98 channel configuration')
    members = Subscription.objects.filter(recipient_id=stream.recipient_id, active=True)
    if set(members.values_list('user_profile_id', flat=True)) != {user.id for user in users.values()}:
        raise ValueError('Expected only synthetic H98 subscribers')
    return stream


def send(messages, stream, user, topic, body):
    previous = list(messages.filter(sender=user).values_list('content', flat=True))
    if previous:
        if previous != [body]:
            raise ValueError('Conflicting H98 message for this topic and sender')
        return
    prepared = internal_prep_stream_message(
        user, stream, topic, body, acting_user=user, limit_unread_user_ids=set()
    )
    if prepared is None:
        raise ValueError('Zulip rejected the H98 message')
    prepared.disable_external_notifications = True
    do_send_messages([prepared])
    if list(messages.filter(sender=user).values_list('content', flat=True)) != [body]:
        raise RuntimeError('H98 message readback failed')


def run(data):
    op = data['op']
    if op == 'poll':
        after = data['after']
        if type(after) is not int or not 0 <= after < 2**63:
            raise ValueError('Invalid H98 cursor')
    elif op in ('read', 'send'):
        topic = data['topic']
        if not isinstance(topic, str) or not re.fullmatch(TOPIC, topic):
            raise ValueError('Invalid H98 topic')
    else:
        raise ValueError('Unknown H98 operation')
    if op == 'send':
        if data['sender'] not in STAFF:
            raise ValueError('Invalid H98 sender')
        check_text(data['body'])
        # Serialize the first channel creation and the check-then-send operation.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext('h98-defense-chat'))")

    realm = Realm.objects.get(string_id='', name=COMPANY)
    users = employees(realm)
    stream = private_channel(realm, users, op == 'send')
    if stream is None:
        return {'channel_id': 0, 'messages': []}

    codes = {user.id: code for code, user in users.items()}
    messages = Message.objects.filter(
        realm=realm, recipient_id=stream.recipient_id, sender_id__in=list(codes)
    ).order_by('id')
    if op == 'poll':
        messages = messages.filter(sender=users['CZ0001'], id__gt=after, subject__regex=TOPIC)[:20]
    else:
        messages = messages.filter(subject=topic)
        if op == 'send':
            send(messages, stream, users[data['sender']], topic, data['body'])

    rows = [
        {'id': pk, 'sender': codes[sender], 'topic': subject, 'body': body}
        for pk, sender, subject, body in messages.values_list('id', 'sender_id', 'subject', 'content')
    ]
    return {'channel_id': stream.id, 'messages': rows}


if request is not None:
    print('H98_RESULT ' + json.dumps(transaction.atomic(run)(request), ensure_ascii=False))
