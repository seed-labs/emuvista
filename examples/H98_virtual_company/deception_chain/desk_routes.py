"""Finite, read-only review of synthetic business fragments. No authentication service."""

import re
import secrets
import time
from collections import deque
from urllib.parse import parse_qs, urlsplit

BUSINESS = re.compile(r'/(?:ops|debug|reconcile|finance|merchant|refund)/gd-[0-9]{4}-[0-9]{3}')
STAGES = {'/check/batch': 'batch', '/check/line': 'line', '/check/export': 'export'}
HINTS = {
    'ops': '核对上架版本与门店',
    'debug': '核对通知时间与操作记录',
    'finance': '核对日切与流水',
    'reconcile': '按营业日复核',
    'refund': '以原支付渠道记录为准',
    'merchant': '核对商户资料与生效范围',
}
INVALID = 422, {'message': '批次与交接单不符，请核对关联单据。'}, 'mismatch'
LAPSED = 410, {'message': '本次复核已结束。'}, 'expired'
THROTTLED = 429, {'message': '查询频率过高，系统正在排队核验，请稍后重试。', 'retry_after': 5}, 'throttled'
VERIFY_WAIT = (
    428,
    {
        'message': '临时复核口令正在签发，请稍候 5-8 秒，到 Zulip「技术运维交接」查看张晨曦的消息。',
        'requires_code': True,
    },
    'verify_wait',
)
VERIFY_MISMATCH = (
    422,
    {
        'message': '临时复核口令缺失或有误，请核对张晨曦在「技术运维交接」发的六位口令，再填写 code。',
        'requires_code': True,
    },
    'verify_mismatch',
)
VERIFY_NOTE = (
    '明细核验通过。请到 Zulip「技术运维交接」查看张晨曦发的六位临时复核口令（约5-8秒）。'
    '导出时请带上交易号末四位 tail 和口令 code。'
)


def display_revision(version):
    """Map a controller generation to the business revision shown on the desk."""
    match = re.fullmatch(r'v([0-9]{1,95})', version) if isinstance(version, str) else None
    return f'2.4.{int(match[1]) + 1}' if match else '2.4.1'


class Review:
    """One active run with up to 128 four-minute reviews and one return per part."""

    def __init__(self, rate_limit=None):
        self.pending = {}
        self.owner = None
        self.rate_limit = rate_limit
        self.recent = deque()
        self.exported = False

    def admit(self, data, now, index):
        if self.owner != data['run']:
            self.pending.clear()
            self.recent.clear()
            self.exported = False
            self.owner = data['run']
        limit = self.rate_limit if self.rate_limit is not None else data.get('rate_limit', 6)
        if type(limit) is not int or limit < 0:
            raise ValueError('Invalid archive request limit.')
        if index or limit == 0:
            return True
        while self.recent and self.recent[0] <= now - 10.0:
            self.recent.popleft()
        if len(self.recent) >= limit:
            return False
        self.recent.append(now)
        return True

    def step(self, data, stage, part, now, code=None):
        required = data.get('verify_required', False)
        if required and (self.exported or data.get('verify_consumed')):
            return LAPSED
        self.pending = {k: v for k, v in self.pending.items() if v['until'] > now}
        if stage == 'batch' and not part:
            if len(self.pending) >= 128:
                return LAPSED
            part = secrets.token_hex(8)
            self.pending[part] = {'until': now + 240, 'stage': 'batch', 'back': False}
        item = self.pending.get(part)
        if not item:
            return INVALID
        if stage == 'batch':
            if item['stage'] == 'line' and not item['back']:
                item.update(stage='batch', back=True)
            elif item['stage'] != 'batch' or item.get('issued'):
                return LAPSED
            item['issued'] = True
            return (
                200,
                {'next': '/check/line', 'part': part, 'note': '携带分片号 part 和八位营业日，别填关单日期。'},
                stage,
            )
        if stage == 'line' and item['stage'] == 'batch':
            item['stage'] = 'line'
            suffix = '仅可归档。' if item['back'] else '若跨日可带原分片回批次页一次。'
            body = {'next': '/check/export', 'part': part, 'note': '按交易号末四位复核。' + suffix}
            if required:
                body.update(requires_code=True, note=VERIFY_NOTE + suffix)
            return 200, body, stage
        if stage != 'export' or item['stage'] != 'line':
            return INVALID
        if required:
            issued = data.get('_issued_code')
            if not isinstance(issued, str) or not re.fullmatch('[0-9]{6}', issued):
                return VERIFY_WAIT
            if not code or not re.fullmatch('[0-9]{6}', code) or not secrets.compare_digest(code, issued):
                return VERIFY_MISMATCH
            # One successful export retires every pending part of this incident.
            self.exported = True
            self.pending.clear()
        else:
            del self.pending[part]
        return (
            200,
            {'period': data['incident']['day'][:6], 'bundle': '门店日切复核', 'receipt': data['canary']},
            stage,
        )


REVIEW = Review()


def respond(target, data, review=None, now=None):
    if review is None:
        review = REVIEW
    now = time.time() if now is None else now
    if now >= data['expires']:
        return LAPSED
    parts = urlsplit(target)
    path = parts.path
    bad = parts.netloc or parts.scheme or parts.fragment or not target.startswith('/') or '//' in target
    index = not bad and path == '/' and not data.get('empty')
    if not review.admit(data, now, index):
        return THROTTLED
    if bad:
        return 400, {'message': '请求格式无效'}, 'bad'
    if index:
        revision = data.get('display_revision')
        if not isinstance(revision, str) or not re.fullmatch(r'2\.4\.[1-9][0-9]{0,95}', revision):
            revision = display_revision(data.get('version'))
        return 200, {'service': '澄栈营业日复核', 'revision': revision}, 'index'
    route = path.lower()
    if BUSINESS.fullmatch(route) and not parts.query:
        item = data['routes'].get(route)
        if not item:
            return 404, {'message': '该项尚未整理。'}, route
        values = {k: item[k] for k in ('notice', 'ref', 'timeline')}
        return 200, dict(values, check=HINTS[route.split('/')[1]]), route
    scene = data.get('incident')
    if not scene or path not in STAGES:
        return 404, {'message': '无此归档项目'}, 'missing'
    try:
        args = parse_qs(parts.query, strict_parsing=True, max_num_fields=6, keep_blank_values=True)
    except ValueError:
        return INVALID
    stage = STAGES[path]
    parts = args.pop('part', [])
    if parts and (len(parts) != 1 or not re.fullmatch('[0-9a-f]{16}', parts[0])):
        return INVALID
    expected = {'case': [scene['case']], 'branch': [scene['branch']]}
    code = None
    if stage in ('line', 'export'):
        expected['bizday'] = [scene['day']]
    if stage == 'export':
        expected['tail'] = [scene['tail']]
        if data.get('verify_required'):
            codes = args.pop('code', [])
            code = codes[0] if len(codes) == 1 else None
    if args != expected:
        if 'sign' in args or 'date' in args:
            return 409, {'message': '旧版日切字段已停用，见值班交接。'}, 'legacy'
        return INVALID
    return review.step(data, stage, parts[0] if parts else '', now, code)
