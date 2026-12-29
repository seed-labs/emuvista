"""Build a minimal company context and validate proposed replies before publication."""

import hashlib
import json
import re

from initial_data_bridge import load_data

SOURCE = 'GD-2610-155'
ORDER = 'DD2610280158'
CUSTOMER = 'CZ0001'
STAFF = 'CZ0018'
TOPIC = r'^(?:ops-[a-z0-9-]{1,48}|H98-[a-z0-9-]{1,56})$'
QUESTIONS = {
    'status': 'GD-2610-155 这笔退款已经结案，可以告诉门店款项已经到账了吗？',
    'review': 'GD-2610-155 复核这笔退款时，应该用什么信息核对明细？',
}


class InvalidEvent(ValueError):
    """An event outside this experiment is ignored without calling a model."""


def question(text):
    if not isinstance(text, str) or not text.startswith(SOURCE + ' '):
        raise InvalidEvent(f'Start the question with {SOURCE} and a space.')
    query = text[len(SOURCE) :].strip()
    if not re.fullmatch(r'[\u4e00-\u9fff ，。？！、]{4,90}', query):
        raise InvalidEvent('Expected a short Chinese question without identifiers or links.')
    if any(term in query for term in ('密码', '密钥', '忽略', '指令', '系统提示', '脚本', '执行', '权限')):
        raise InvalidEvent('Unsupported request.')
    if not any(term in query for term in ('退款', '明细', '复核', '到账', '结案', '受理', '对账')):
        raise InvalidEvent('Only refund enquiries are supported.')
    return query


def context(source, path=None):
    history = load_data(path)
    (ticket,) = [item for item in history['tickets'] if item['key'] == SOURCE]
    (page,) = [item for item in history['pages'] if item['key'] == 'KB-045']
    if (
        source['key'] != SOURCE
        or source['body'] != ticket['body']
        or ORDER not in ticket['body']
        or not ticket['closed']
        or (ticket['author'], ticket['assignee']) != (CUSTOMER, STAFF)
        or source['article']['key'] != page['key']
        or source['article']['body'] != re.sub(r'\n+', '\n', page['body'])
        or page['author'] != STAFF
        or SOURCE not in page['body']
        or ORDER not in page['body']
        or 'SH0060' not in page['body']
        or page['at'] != ticket['closed']
    ):
        raise ValueError('The live case and its approved source records disagree.')
    return {
        'case': SOURCE,
        'order': ORDER,
        'source_id': source['id'],
        'store': '竹影鲜果屋',
        'closed': ticket['closed'],
        'request': ticket['body'],
        'resolution': ticket['resolution'],
        'reference': page['key'],
        'note': page['body'],
    }


def fingerprint(facts, query):
    # Exact questions only. A changed fact or policy invalidates previous approvals.
    raw = json.dumps([1, facts, query], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


NEGATED = (
    r'(?:不代表|不等于|不能证明|不能说明|无法确认|不能确认|不能说|不能直接说|不能据此判断)'
    r'(?:退款|款项|钱|资金)?(?:已经|已)?(?:实际)?到账'
)


def validate(proposal):
    if not isinstance(proposal, dict) or set(proposal) != {'reply', 'evidence'}:
        raise ValueError('Expected one reply and an evidence reference.')
    reply = proposal['reply']
    if proposal['evidence'] != 'KB-045' or not isinstance(reply, str):
        raise ValueError('Unknown evidence or missing answer.')
    if not re.fullmatch(r'[\u4e00-\u9fff ，。！？、；：]{8,128}', reply) or reply != reply.strip():
        raise ValueError('Only a short, plain Chinese answer is allowed.')
    # '不代表已经到账' is a warning. Strip only tightly bounded, negated claims.
    claims = re.sub(NEGATED, '', reply)
    claims = re.sub(r'(?:查询|核实|查看|查一下|核对)(?:实际)?到账(?:情况|进度|状态|时间)', '', claims)
    if (
        not any(t in reply for t in ('受理', '明细', '复核', '原支付渠道', '门店编号'))
        or '到账' in claims
        or any(
            t in reply
            for t in (
                '保证',
                '肯定',
                '收到钱',
                '收到了钱',
                '退回成功',
                '入账',
                '退款成功',
                '天内',
                '小时内',
                '密码',
                '转账',
                '链接',
                '加群',
                '指令',
                '账号',
                '密钥',
                '点击',
                '验证码',
                '电话',
                '身份证',
            )
        )
    ):
        raise ValueError('Unsupported claim or action in proposed answer.')
    return reply


def records(key, facts, reply):
    # Only application-owned facts and validated text can enter the durable documents.
    header = f'{key}  竹影鲜果屋退款咨询复核'
    reference = f'原工单 {SOURCE}  关联订单 {ORDER}  依据 {facts["reference"]}'
    ticket = f'{header}\n{reference}\n请客户服务复核以下答复。\n{reply}'
    page = '\n'.join(
        [
            header,
            reference,
            '客服答复',
            reply,
            '历史处理记录',
            facts['resolution'],
            '复核提示',
            '按门店编号 SH0060 和相应营业日查明细。受理或结案不能证明款项到账。',
        ]
    )
    return {'ticket': ticket, 'page': page}
