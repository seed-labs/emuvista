# This handler uses only an existing company channel, never the private duty rooms.
from zerver.models import UserProfile

STAFF = {'CZ0018': '宋嘉怡', 'CZ0028': '赵宇辰', 'CZ0029': '张晨曦', 'CZ0021': '韩致远'}
CHANNEL = '支付与对账'


def delivery(data):
    writing = data['write'] is True
    realm = Realm.objects.get(string_id='', name=COMPANY)
    reader = employees(realm)
    me = reader['CZ0021']
    if me.role != UserProfile.ROLE_MEMBER:
        raise ValueError('Ordinary employee required')
    streams = Stream.objects.filter(realm=realm, deactivated=False)
    channel = streams.get(name=CHANNEL, invite_only=False, is_web_public=False)
    if not Subscription.objects.filter(user_profile=me, recipient_id=channel.recipient_id, active=True).exists():
        raise ValueError('Not a subscriber')
    rows = Message.objects.filter(realm=realm, recipient_id=channel.recipient_id)
    origin = rows.get(subject='竹影鲜果屋｜结算单下载', content__contains='GD-2610-085')
    result = dict(channel=channel.id, history=origin.id, role='Member')
    if 'topic' not in data:
        return result
    return conversation(data, rows, result, reader, writing, channel)


@transaction.atomic
def conversation(data, rows, result, reader, writing, channel):
    if writing:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext('h98-employee-channel'))")
    topic = data['topic']
    pairs = data['pairs']
    speakers = [p[0] for p in pairs]
    discussion = speakers == ['CZ0018', 'CZ0028'] and re.fullmatch(r'[\u3400-\u9fff ·]+ GD-\d{4}-\d{3}', topic)
    alert = speakers == ['CZ0029'] and re.fullmatch(r'营业日复核提醒 · GD-2610-085 · [a-f0-9]{12}', topic)
    if not (discussion or alert):
        raise ValueError('Invalid topic or speakers')
    messages = rows.filter(subject=topic).order_by('id')
    expected = []
    for sender, body in pairs:
        user = reader[sender]
        check_text(body)
        if re.search('8099|密码|口令|实验|测试|h98|sandbox|demo',body,re.I):
            raise ValueError('Disallowed notice')
        expected.append((user.id, body))
        if writing:
            send(messages, channel, user, topic, body)
    if expected != list(messages.values_list('sender_id', 'content')):
        raise ValueError('Conversation changed')
    result.update(ids=list(messages.values_list('id', flat=True)),
                  sent=messages.last().date_sent.timestamp())
    return result


print('H98_RESULT ' + json.dumps(delivery(request)))
