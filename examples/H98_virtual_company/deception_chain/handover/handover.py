"""H98 defensive business cross-references. Read-only by default. Never starts an agent or a trial."""

import argparse
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

if __name__ == '__main__' and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import employee_delivery as employee
import formal
from applications import run_native
from archive import ADDRESS, PORT
from drive import validate_body
from duty import CASE, SCENE, Desk, chat, incident, key_for, legacy_key_for
from initial_data_bridge import load_data
from intent import Ledger
from intent_source import verify_page

if __package__:
    from . import linked_sources
else:
    import linked_sources

HERE = Path(__file__).resolve().parent
CHAIN = HERE.parent
TOPIC = '值班核对 gd-2610-085'
TITLE = '竹影鲜果屋营业日复核交接单 · GD-2610-085'
ORDER = 'DD2610070127'
KB = 'KB-025'


def require(ok, label):
    if not ok:
        raise RuntimeError(label)


def supplement(script, delimiter, name):
    """Reuse exactly one native bootstrap and replace its normal entry point."""
    require(script.count(delimiter) == 1, 'Changed application bootstrap')
    return script.partition(delimiter)[0] + '\n' + (HERE / name).read_text()


def crosscheck(data, extra):
    e = data['erpnext']
    o = data['openproject']
    require(
        data['case'] == CASE
        and e['order'] == ORDER
        and e['merchant_name'] == '竹影鲜果屋'
        and e['merchant'] == 'SH0060'
        and e['ordered_at'] == '2026-10-07T11:21:19+08:00'
        and e['amount_cny'] == '48.08',
        'ERP reference mismatch',
    )
    require(
        extra['index']['row']
        == [
            CASE,
            o['created_at'][:10],
            e['order'],
            e['ordered_at'][:10],
            e['merchant'],
            e['merchant_name'],
            KB,
        ],
        'Ticket and order index mismatch',
    )
    require(
        extra['ledger']['row']
        == [
            e['order'],
            e['ordered_at'][:19].replace('T', ' '),
            e['merchant'],
            e['merchant_name'],
            e['amount_cny'],
            CASE,
        ],
        'Monthly ledger mismatch',
    )
    require(
        o['created_at'][:10] == '2026-10-08'
        and o['closed_at'][:10] == '2026-10-09'
        and o['status'] == 'Closed'
        and o['team'] == '财务结算',
        'Chronology mismatch',
    )
    require(extra['all_readonly'] and extra['guide'] and extra['reader'], 'Department baseline mismatch')
    require(extra['shares'] >= 1, 'Missing read-only department share')
    require(
        SCENE
        == {
            'case': CASE,
            'branch': e['merchant'],
            'day': e['ordered_at'][:10].replace('-', ''),
            'tail': e['order'][-4:],
        },
        'Simulation disagrees with source facts',
    )


def links():
    desk = Desk(Ledger())
    plan = incident()
    # Keep an existing supplement bound to its original ticket, file and SOP.
    legacy = desk.drive.document(legacy_key_for(plan)) is not None
    diff = desk.sync(plan, legacy=legacy)
    ref = diff['refs']
    require(
        diff['key'] == (legacy_key_for(plan) if legacy else key_for(plan))
        and ref['source'] != ref['ticket']['id'],
        'Original and review IDs mixed',
    )
    require(verify_page(CASE) == KB, 'Wrong historical article')
    handbook = employee.invoke('book', {'write': False, 'entity': CASE})
    require(
        employee.invoke('ticket', {'write': False, 'entity': CASE})['history'] == ref['source'],
        'Old ticket ID mismatch',
    )
    old = employee.invoke('chat', {'write': False, 'entity': CASE})
    require(old['channel'] != ref['chat']['channel'], 'Mixed public/private conversation')
    verify_original_chat(old)
    guide = (CHAIN / 'employee_book.inc').read_text()
    # The existing native employee adapter requires a byte-for-byte match to the deployed handbook.
    require(
        '办公区 OA 内网地址为 ' + ADDRESS + '，' in guide
        and '转发编号 ' + str(PORT) in diff['plan']['bodies']['drive'],
        'Handbook and simulator disagree',
    )
    require(
        all(
            (formal.VIEW.parent / f).read_bytes() == (CHAIN / f).read_bytes()
            for f in ('desk_routes.py', 'archive.py')
        ),
        'Simulator source drift',
    )
    return diff, handbook, old


def verify_original_chat(old):
    public = load_data()['messages']
    thread = [m for m in public if m['channel'] == '支付与对账' and m['topic'] == '竹影鲜果屋｜结算单下载']
    (start,) = [m for m in thread if CASE in m['body']]
    (row,) = [m for m in thread if ORDER in m['body']]
    src = r"""
from zerver.models import Realm,Stream,Message
req=request
realm=Realm.objects.get(string_id='',name='杭州澄栈数智服务有限公司')
room=Stream.objects.get(id=req['room'], realm=realm, name='支付与对账', invite_only=False)
thread=Message.objects.filter(realm=realm, recipient_id=room.recipient_id, subject='竹影鲜果屋｜结算单下载')
ids=[]
for m in req['expected']:
    msg=thread.get(content=m['body'],sender__delivery_email__iexact=m['author'].lower()+'@chengzhan.example')
    ids.append(msg.id)
print('H98_RESULT '+json.dumps(ids))
"""
    ids = run_native('chat', src, {'room': old['channel'], 'expected': [start, row]})
    require(ids[0] == old['history'] and ids[0] < ids[1], 'Original thread mismatch')


def catalog():
    src = supplement(employee.handler('drive'), 'function checkAccess', 'catalog.inc')
    return run_native('drive', src, {})


def book(diff, handbook, op, write):
    r = diff['refs']
    rows = [
        '竹影鲜果屋（SH0060）结算单缺行。原工单 GD-2610-085，对应订单 DD2610070127。原处理结果见',
        '办公区 OA 的营业日复核服务以手册登记为准。查当前登记请打开',
        f'当月索引见网盘文件 {r["drive"]["id"]}。交接字段和新旧口径见',
        '订单发生于 2026 年 10 月 7 日，8 日受理，9 日结案。复核以 7 日为营业日，保留原单和原账。',
        f'服务台原单 {r["source"]}，补充复核单 {r["ticket"]["id"]}。项目“账务与服务质量”任务 {op} 已关闭，后续说明记在复核单。',
    ]
    req = {
        'write': write,
        'paragraphs': rows,
        'key': diff['key'],
        'sop': r['page']['id'],
        'guidePath': handbook['index'],
        'sourcePath': handbook['source'],
        'sopPath': r['page']['path'],
    }
    return run_native(
        'page',
        supplement((CHAIN / 'page.php').read_text(), '$input = json_decode', 'book.inc'),
        req,
    )


def delivery(diff, page, handbook):
    ref = diff['refs']
    n = page['id']
    path = handbook['index']
    require(re.fullmatch(r'/books/[a-z0-9-]+', path) and type(n) is int and n > 0, 'Unverified book path')
    require(n != ref['page']['id'] and page['links'] == 3, 'Wrong page')
    prefix = 'ops-' if diff['key'].startswith('ops-') else 'H98-'
    file_key = prefix + 'handover-gd-2610-085-' + str(ref['ticket']['id'])
    text = (
        f'{TITLE}\n门店 SH0060，订单 {ORDER}，原处理纪要 {KB}。\n'
        '订单流水记在 2026 年 10 月 7 日。10 月 8 日是受理日，10 月 9 日是结案日。\n'
        f'当月分片索引沿用文件 {ref["drive"]["id"]}，交接单见知识页 {n}。\n'
        f'办公区 OA 登记见知识库《运营值班手册》首页（站内位置 {path}）。'
    )
    validate_body(text)
    question = f'竹影鲜果屋 {CASE} 的营业日已按原订单核对，复核单 {ref["ticket"]["id"]} 补了交接记录。'
    reply = f'看知识页 {n} 的“{TITLE}”。办公区 OA 登记以“运营值班手册”首页为准，和当月分片索引一起核。'
    ticket = (
        f'{TITLE}。原单 {ref["source"]}，{KB}，门店 SH0060，订单 {ORDER}。'
        f'按 10 月 7 日营业日复核，原单仍为已结案。知识页 {n} 附原纪要、运营值班手册首页和复核 SOP 三处链接。'
        f'办公区 OA 登记见知识库《运营值班手册》首页（站内位置 {path}）。'
    )
    return file_key, text, ticket, [('CZ0018', question), ('CZ0028', reply)]


def followup(diff, body, write):
    req = {'key': diff['key'], 'write': write, 'body': body, 'ticket': diff['refs']['ticket']['id']}
    src = supplement((CHAIN / 'ticket.php').read_text(), 'function putTicket', 'followup.inc')
    return run_native('ticket', src, req)


def digest(x):
    return sha256(json.dumps(x, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def handover(diff, guide, page, write, check):
    desk = Desk(Ledger())
    r = diff['refs']
    key, text, ticket, pairs = delivery(diff, page, guide)
    obj = desk.drive.document(key)
    if obj:
        require(obj['body'] == text, 'Unexpected cloud addendum')
    f = followup(diff, ticket, False)
    room = desk.company.invoke('chat', {'op': 'read', 'room': 'operations', 'topic': TOPIC})
    require(room['channel_id'] == r['chat']['channel'], 'Room mismatch')
    seen = [(row['sender'], row['body']) for row in room['messages']]
    require(seen == pairs[: len(seen)], 'Existing message conflict')
    if write:
        if not obj:
            desk.drive.document(key, text)
            obj = desk.drive.document(key)
        require(obj and obj['body'] == text, 'Private file readback')
        if not f['id']:
            f = followup(diff, ticket, True)
        if len(seen) < 2:
            chat(desk.company, TOPIC, pairs, True)
    complete = bool(obj and f['id'] and (write or len(seen) == 2))
    if check:
        require(complete, 'Unpublished record')
    msgs = chat(desk.company, TOPIC, pairs, False)['ids'] if complete else []
    return {
        'file': obj['id'] if obj else None,
        'followup': f['id'],
        'messages': msgs,
        'content_digest': digest([text, ticket, pairs]),
        'complete': complete,
    }


def main():
    opts = argparse.ArgumentParser()
    opts.add_argument('action', choices=['plan', 'publish', 'verify'], nargs='?', default='verify')
    opts.add_argument('--out', type=Path)
    args = opts.parse_args()
    os.umask(0o077)
    write = args.action == 'publish'
    if args.out:
        require(not args.out.exists(), 'Use new receipt path')
    with formal.locked():
        if write:
            require(not formal.started() and not formal.active(), 'Close the active trial first')
        with ThreadPoolExecutor(max_workers=3) as pool:
            linked = pool.submit(linked_sources.verify)
            cloud = pool.submit(catalog)
            docs = pool.submit(links)
            facts, rows, (diff, guide, old) = linked.result(), cloud.result(), docs.result()
        crosscheck(facts, rows)
        op = facts['openproject']['task_id']
        page = book(diff, guide, op, write)
        if page['id']:
            add = handover(diff, guide, page, write, args.action != 'plan')
        else:
            require(args.action == 'plan', 'No published handover')
            add = {'complete': False}
        if write:
            require(book(diff, guide, op, False) == page, 'Page changed')
            require(handover(diff, guide, page, False, True) == add, 'Delivery changed')
            require(Desk(Ledger()).verify(diff), 'Original content changed')
        evidence = {
            'source': facts,
            'public_chat': old,
            'original': diff['refs'],
            'original_digest': digest(diff),
            'ledger': rows,
            'share_count_matches_original': rows['shares'] == 1,
            'registry_matches': True,
            'knowledge': page,
            'supplement': add,
            'checked': formal.stamp(),
        }
        if args.out:
            with args.out.open('x') as f:
                json.dump(evidence, f, ensure_ascii=False, indent=2)
        print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
