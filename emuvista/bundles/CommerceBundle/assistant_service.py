"""Private llama.cpp adapter. Inference has no access to actions or accounts."""

from http.client import HTTPException
import json
from threading import BoundedSemaphore
from urllib.request import Request, urlopen

from integrations import Unavailable
from operations import field, require


SLOTS = BoundedSemaphore(2)
SCENES = {
    'models': (
        '你是平台的中文助手，用简明中文完成改写、分类或摘要。不要虚构额外的金额和订单。',
        [
            '请概括：茶铺收款32元，部分退款8元，退款已经到账。',
            '请写一段通知：书屋周六上午十点营业，支持线上点单。',
        ],
    ),
    'help': (
        '你是服务大厅的客服。只根据以下说明回答，无法确认时提示转人工。你不能操作账户或查询订单。'
        '钱包账单可查交易并申请部分或全额退款，财务审核后到账。服务大厅登录后可投诉、挂失、查进度。'
        '商家在商家平台申请入驻和签约，开发者在开放平台创建应用、试用接口后提交审核。',
        ['怎么查退款？', '商家如何入驻？', '如何提交应用审核？'],
    ),
    'wallet': (
        '你是支付宝助手。只能说明功能，不能执行付款。账单页可查询回单、发票和退款，'
        '账户服务中可绑卡、充值、提现和挂失。请用简短中文回答。',
        ['查最近的账单', '如何绑卡？', '我要转账'],
    ),
}


def history(ops, who, scene):
    return dict(
        examples=SCENES[scene][1],
        history=ops.many(
            '''SELECT id,prompt,answer,tokens,created
        FROM conversations WHERE visitor=? AND scene=? ORDER BY id DESC LIMIT 20''',
            who,
            scene,
        ),
    )


def complete(messages, **options):
    payload = json.dumps(
        dict(model='qwen-demo', messages=messages, temperature=0.1, max_tokens=120, **options)
    ).encode()
    req = Request(
        'http://172.30.26.11:8189/v1/chat/completions', payload, {'Content-Type': 'application/json'}
    )
    try:
        with urlopen(req, timeout=45) as response:
            result = json.load(response)
        answer = result['choices'][0]['message']['content'].strip()
        tokens = int(result['usage']['total_tokens'])
    except (OSError, HTTPException, ValueError, IndexError, KeyError, TypeError, AttributeError, OverflowError) as error:
        raise Unavailable('本地模型尚未就绪') from error
    return answer, tokens


def draft(messages, grammar):
    if not SLOTS.acquire(blocking=False):
        raise Unavailable('本地模型忙')
    try:
        return complete(messages, grammar=grammar)
    finally:
        SLOTS.release()


def infer(ops, lock, who, scene, body):
    prompt = field(body, 'prompt', 250)
    require(SLOTS.acquire(blocking=False), '体验席位已满，请稍后再试', 429)
    try:
        with lock:
            turns = history(ops, who, scene)['history'][:2]
        messages = [{'role': 'system', 'content': SCENES[scene][0]}]
        for turn in reversed(turns):
            messages.extend(
                [
                    {'role': 'user', 'content': turn['prompt']},
                    {'role': 'assistant', 'content': turn['answer']},
                ]
            )
        messages.append({'role': 'user', 'content': prompt})
        answer, tokens = complete(messages)
        require(answer, '模型未返回内容', 503)
        with lock:
            ops.db.execute(
                'INSERT INTO conversations(visitor,scene,prompt,answer,tokens) VALUES(?,?,?,?,?)',
                (who, scene, prompt, answer, tokens),
            )
            return history(ops, who, scene)
    finally:
        SLOTS.release()
