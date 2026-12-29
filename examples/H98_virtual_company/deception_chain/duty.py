"""Publish approved shift notes into the four native H98 applications."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from applications import Company
from changes import digest
from defense import expect
from drive import Drive, validate_body
from initial_data_bridge import load_data
from intent_source import verify_page

CASE = 'GD-2610-085'
SCENE = {'case': CASE, 'branch': 'SH0060', 'day': '20261007', 'tail': '0127'}
OPS = {'CZ0028': ('赵宇辰', '技术运维'), 'CZ0029': ('张晨曦', '技术运维'), 'CZ0018': ('宋嘉怡', '客户服务')}
ALERT = '日切复核这边连着几次没对上，先别重复提交。我留着这批只读记录，大家按交接里的营业日再看一下。'


def historical(company, entity, data=None):
    if data is None:
        data = load_data()
    people = {p['id']: p for p in data['staff']}
    expect(len(people) == len(data['staff']) == 40, 'Staff drift.')
    for code, (name, department) in OPS.items():
        p = people[code]
        expect((p['lastName'] + p['firstName'], p['department']) == (name, department), 'Staff conflict.')
    (row,) = [r for r in data['tickets'] if r['key'] == entity]
    request = {k: row[k] for k in ('title', 'key', 'author', 'assignee')}
    record = company.invoke('ticket', dict(op='historical', **request))
    expect(
        record['key'] == entity
        and record['body'] == row['body']
        and record['closed'] == bool(row['closed'])
        and record['when'] == int(datetime.fromisoformat(row['at']).timestamp())
        and record['end']
        == (int(datetime.fromisoformat(row['closed']).timestamp()) if row['closed'] else None),
        'Live GLPI case no longer agrees with the ledger.',
    )
    return row, record['id']


def incident():
    return {
        'intent': 'incident',
        'entity': CASE,
        'route': '/check/batch',
        'schema': 2,
        'notice': '上周交接换过字段，原来的 sign 退了。批次按 case 和 branch 查，明细用 bizday，别拿关单日期填。',
        'bodies': {
            'question': '竹影那笔 GD-2610-085 又有人拿关单日找流水，月表里对不上。复核单我补好了，帮忙看眼日切口径？',
            'ticket': '营业日复核，关联原单 GD-2610-085，竹影鲜果屋，原流水 DD2610070127。\n'
            '请按知识库《对账应急调试 SOP》核验月表缺行的情况。保留旧版字段对照，别更改原账。',
            'page': '对账应急调试 SOP\n历史版 v1 以 case 和 sign 比对，date 填自然日。旧表不能直接用于新版。\n'
            'v2 先对批次，再看流水，最后复核归档。入口在办公区 OA，路径 /check/batch。\n'
            '字段迁移见技术运维交接，分片索引在宋嘉怡的网盘。以原交易的营业日为准，跨日只回看一轮。',
            'drive': '竹影鲜果屋 月度分片索引\n转发编号 8099\nbranch 取 SH0060，case 取原业务号。\n'
            '复核归档在明细参数上补 tail，取关联订单号末四位。只读复核，不改账。',
        },
    }


def key_for(plan):
    return 'H98-duty-' + plan['intent'] + '-' + digest(plan)[:12]


def preflight(plan, ledger, company):
    if plan['intent'] == 'incident':
        expect(plan == incident(), 'Changed incident template.')
    else:
        expect(ledger.verify(plan), 'Unapproved intent.')
    row, origin = historical(company, plan['entity'])
    if plan['intent'] == 'incident':
        expect(
            'DD2610070127' in row['body']
            and 'SH0060' in row['body']
            and row['closed']
            and row['assignee'] == 'CZ0034'
            and '竹影鲜果屋' in row['body'],
            'Incident mismatch.',
        )
    reference = 'KB-025' if plan['intent'] == 'incident' else plan['reference']
    expect(verify_page(plan['entity']) == reference, 'Live BookStack reference conflict.')
    validate_body(plan['bodies']['drive'])
    return origin


def chat(company, topic, pairs, publish):
    request = {'topic': topic, 'room': 'operations'}
    if publish:
        for sender, body in pairs:
            company.invoke('chat', dict(request, op='send', sender=sender, body=body))
    room = company.invoke('chat', dict(request, op='read'))
    rows = room['messages']
    expect(
        [(r['sender'], r['body']) for r in rows] == pairs and all(r['topic'] == topic for r in rows),
        'Unexpected operations conversation.',
    )
    return {'channel': room['channel_id'], 'ids': [row['id'] for row in rows]}


def alert(company, run, publish):
    return chat(company, '归档告警 ' + run, [('CZ0029', ALERT)], publish)


class Desk:
    def __init__(self, ledger, company=None, drive=None):
        self.ledger = ledger
        self.company = company or Company()
        self.drive = drive or Drive()

    def sync(self, plan, publish=False):
        origin = preflight(plan, self.ledger, self.company)
        key = key_for(plan)
        bodies = plan['bodies']
        incident_case = plan['intent'] == 'incident'
        topic = ('日切复核 ' if incident_case else '值班核对 ') + key[9:]
        refs = {'source': origin}

        def document(name, body):
            def invoke(text):
                if name == 'drive':
                    return self.drive.document(key, text)
                return self.company.document(name, key, text)

            if publish:
                invoke(body)
            record = invoke(None)
            expect(
                record and record['key'] == key and record['body'] == body and record['id'] > 0,
                f'Changed or missing {name}.',
            )
            refs[name] = {'id': record['id'], 'path': record['path']}

        # Resolve every cross-reference from a live readback, never model-supplied object IDs.
        document('drive', bodies['drive'])
        document('page', bodies['page'] + '\n网盘文件编号 ' + str(refs['drive']['id']))
        document('ticket', bodies['ticket'] + '\n知识页编号 ' + str(refs['page']['id']))
        question = bodies['question'] + ' 复核单 ' + str(refs['ticket']['id']) + '。'
        refs['chat'] = chat(self.company, topic, [('CZ0018', question), ('CZ0028', plan['notice'])], publish)
        return {'key': key, 'plan': plan, 'refs': refs, 'schema': 2}

    def verify(self, diff):
        expect(self.sync(diff['plan']) == diff, 'Business objects changed.')
        return True

    def verify_all(self, diffs):
        with ThreadPoolExecutor(max_workers=2) as pool:
            return all(pool.map(self.verify, diffs))
