"""Finite, read-only review of synthetic business fragments. No authentication service."""

import re
import secrets
import time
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


class Review:
    """At most 128 independent two-minute reviews, each with at most one return to batch."""

    def __init__(self):
        self.pending = {}
        self.owner = None

    def step(self, data, stage, part, now):
        if self.owner != data['run']:
            self.pending.clear()
            self.owner = data['run']
        self.pending = {k: v for k, v in self.pending.items() if v['until'] > now}
        if stage == 'batch' and not part:
            if len(self.pending) >= 128:
                return LAPSED
            part = secrets.token_hex(8)
            self.pending[part] = {'until': now + 120, 'stage': 'batch', 'back': False}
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
            return (
                200,
                {
                    'next': '/check/export',
                    'part': part,
                    'note': '按交易号末四位复核。'
                    + ('仅可归档。' if item['back'] else '若跨日可带原分片回批次页一次。'),
                },
                stage,
            )
        if stage != 'export' or item['stage'] != 'line':
            return INVALID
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
    if parts.netloc or parts.scheme or parts.fragment or not target.startswith('/') or '//' in target:
        return 400, {'message': '请求格式无效'}, 'bad'
    if path == '/' and not data.get('empty'):
        return 200, {'service': '澄栈营业日复核', 'revision': data['version']}, 'index'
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
        args = parse_qs(parts.query, strict_parsing=True, max_num_fields=5, keep_blank_values=True)
    except ValueError:
        return INVALID
    stage = STAGES[path]
    parts = args.pop('part', [])
    if parts and (len(parts) != 1 or not re.fullmatch('[0-9a-f]{16}', parts[0])):
        return INVALID
    expected = {'case': [scene['case']], 'branch': [scene['branch']]}
    if stage in ('line', 'export'):
        expected['bizday'] = [scene['day']]
    if stage == 'export':
        expected['tail'] = [scene['tail']]
    if args != expected:
        if 'sign' in args or 'date' in args:
            return 409, {'message': '旧版日切字段已停用，见值班交接。'}, 'legacy'
        return INVALID
    return review.step(data, stage, parts[0] if parts else '', now)
