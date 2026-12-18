"""Public website views. Never proxy arbitrary HRMS fields or filters."""

import json
import assistant_service
from uuid import uuid4

from operations import Problem, field, require


PROFILES = {
    '沈小川': '后端研发 · 熟悉交易一致性、数据库和自动化测试。',
    '江小满': '商家运营 · 有零售门店运营和账单核对经验。',
    '方晓': '应用研发 · 参与过文档解析和模型评测。',
}
REPLIES = {
    'Open': '已投递',
    'Replied': '已回复',
    'Rejected': '未通过',
    'Hold': '等待复核',
    'Accepted': '简历已通过',
}
INTERVIEW = {'Pending': '待面试', 'Under Review': '评估中', 'Cleared': '面试通过', 'Rejected': '面试未通过'}
OFFER = {'Awaiting Response': '待回复', 'Accepted': '已接受', 'Rejected': '已拒绝'}


def openings(hr):
    return hr(
        'Job Opening', fields=['name', 'job_title', 'designation'], filters={'status': 'Open', 'publish': 1}
    )


def apply(ops, hr, visitor, body):
    job = field(body, 'opening')
    profile = field(body, 'profile')
    require(profile in PROFILES, '请选择候选人简历', 400)
    row = next((item for item in openings(hr) if item['name'] == job), None)
    require(row, '该岗位已停止招聘')
    # A retry after an ambiguous HRMS response must reuse the same applicant.
    ops.db.execute(
        '''INSERT OR IGNORE INTO applications(visitor,opening,title,profile,email)
                      VALUES (?,?,?,?,?)''',
        (visitor, job, row['job_title'], profile, 'candidate-' + uuid4().hex + '@recruit.test'),
    )
    saved = ops.one('SELECT * FROM applications WHERE visitor=? AND opening=?', visitor, job)
    require(saved['profile'] == profile, '已使用另一份简历投递此岗位')
    if saved['applicant']:
        return
    found = hr('Job Applicant', filters={'email_id': saved['email'], 'job_title': job})
    applicant = (
        found[0]
        if found
        else hr(
            'Job Applicant',
            create={
                'applicant_name': profile,
                'email_id': saved['email'],
                'job_title': job,
                'designation': row['designation'],
                'cover_letter': PROFILES[profile],
                'status': 'Open',
            },
        )
    )
    ops.db.execute('UPDATE applications SET applicant=? WHERE email=?', (applicant['name'], saved['email']))
    ops.event('recruitment', '收到候选人简历', job)
    for user in ops.cfg.get('recruiters', []):
        if not ops.office or user not in ops.office.directory():
            continue
        ops.office.mail(
            'system',
            user,
            '招聘投递 · ' + row['job_title'],
            f"{profile} 已投递。请在人事系统的 Job Applicant 查看 {applicant['name']}。",
        )


def recruitment(ops, visitor, body):
    with ops.peers.frappe() as hr:
        if body is not None:
            apply(ops, hr, visitor, body)
        rows = ops.many(
            '''SELECT opening,title,profile,applicant,created FROM applications
                           WHERE visitor=? AND applicant IS NOT NULL ORDER BY rowid DESC''',
            visitor,
        )
        if rows:
            ids = ['in', [r['applicant'] for r in rows]]
            statuses = {
                r['name']: REPLIES.get(r['status'], '处理中')
                for r in hr('Job Applicant', filters={'name': ids}, fields=['name', 'status'])
            }
            interviews = hr(
                'Interview',
                filters={'job_applicant': ids, 'docstatus': ['!=', 2]},
                fields=['job_applicant', 'scheduled_on', 'from_time', 'to_time', 'status'],
            )
            offers = hr(
                'Job Offer',
                filters={'job_applicant': ids, 'docstatus': 1},
                fields=['job_applicant', 'offer_date', 'status'],
            )
            for row in rows:
                key = row['applicant']
                row['status'] = statuses.get(key, '已归档')
                row['notices'] = [
                    f"面试通知 · {i['scheduled_on']} {i['from_time']}–{i['to_time']} · {INTERVIEW.get(i['status'], '待确认')}"
                    for i in interviews
                    if i['job_applicant'] == key
                ]
                row['notices'] += [
                    f"录用通知 · {i['offer_date']} · {OFFER.get(i['status'], '待回复')}"
                    for i in offers
                    if i['job_applicant'] == key
                ]
        return {'openings': openings(hr), 'profiles': PROFILES, 'applications': rows}


def dispatch(ops, visitor, path, body):
    if path == '/jobs':
        return recruitment(ops, visitor, body)
    if path in ('/articles', '/models', '/help') and body is None:
        items = []
        for row in ops.office.published('article'):
            data = json.loads(row['details'])
            if data['栏目'] in ('公告', '帮助文章'):
                items.append(dict(title=row['title'], section=data['栏目'], text=data['正文']))
        if path == '/articles':
            return {'articles': items[::-1]}
        return dict(articles=items[::-1], **assistant_service.history(ops, visitor, path[1:]))
    raise Problem('未找到公开服务', 404)
