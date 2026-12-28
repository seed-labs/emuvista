"""Seed H98 collaboration tools through their own APIs, preserving edits on restart."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import ssl
import time
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from integrations import basic, request, Unavailable


def handbook(cfg):
    source = cfg['knowledge']
    headers = {'Authorization': 'Token ' + source['token_id'] + ':' + source['token_secret']}
    def api(path, data=None, method=None):
        return request(source['url'] + '/api/' + path, data, headers=headers, method=method)
    name = '支付宝商家服务 · 运营手册'
    def find_book(title):
        books = api('books?' + urlencode({'filter[name]': title}))['data']
        return next((book for book in books if book['name'] == title), None)
    book = find_book(name)
    if book is None:
        book = find_book(name + '（仿真）')
        if book:
            api('books/' + str(book['id']), {'name': name}, method='PUT')
        else:
            book = api('books', {'name': name})
    existing = {p['name'] for p in api('books/' + str(book['id']))['contents']}
    for title, text in [
        ('商家签约与小程序上架', '在运营中心核对商家申请，在 ERP 客户档案确认主体。门店签约后提交应用。审核通过后，在个人钱包核对小程序是否可见。'),
        ('部分退款与日终对账', '使用钱包流水号定位原付款，核对可退余额。财务审批后，按原交易及退款两张回执核对净额。例：收款 32 元、退款 8 元，净额 24 元。'),
        ('受托服务与权限', '服务商只能查看授权范围内的交易及批次。撤销授权后请重新查询，原记录保留在商户侧。'),
        ('客户咨询与复核', '在客户服务中按 GLPI 编号查找咨询，核对交易状态后回复。出现账本差异时保留交易编号，交由财务复核。'),
    ]:
        if title not in existing:
            api('pages', {'book_id': book['id'], 'name': title, 'html': '<p>' + text + '</p>'})


def tasks(cfg):
    source = cfg['projects']
    headers = {'Authorization': basic('apikey', source['token']), 'Host': source['host']}
    def api(path, data=None):
        return request(source['url'] + '/api/v3/' + path, data, headers=headers)
    root = 'projects/company-operations/'
    existing = {row['subject'] for row in api(root + 'work_packages?pageSize=100')['_embedded']['elements']}
    kind = api(root + 'types')['_embedded']['elements'][0]['_links']['self']['href']
    for task in cfg['tasks']:
        if task['subject'] not in existing:
            api(root + 'work_packages', {'subject': task['subject'],
                'description': {'format': 'markdown', 'raw': task['description']},
                '_links': {'type': {'href': kind}}})


def files(cfg):
    cloud = cfg['cloud']
    headers = {'Authorization': basic(cloud['user'], cloud['password']), 'OCS-APIRequest': 'true'}
    # Nextcloud can be healthy before the ERP directory has provisioned employees.
    # Wait for their accounts before posting shares, which are rate limited.
    users = request(cloud['url'] + '/ocs/v2.php/cloud/users?format=json', headers=headers)
    if not set(cfg['employees']).issubset(users['ocs']['data']['users']):
        raise Unavailable('Employee accounts are still being provisioned')
    path = '/湖畔茶铺-对账示例.csv'
    target = cloud['url'] + '/remote.php/dav/files/' + cloud['user'] + quote(path)
    body = '商家订单号,门店,支付金额,退款金额,净额\r\nHP-0520,湖畔茶铺,32.00,8.00,24.00\r\n'
    try:
        with urlopen(Request(target, data=body.encode('utf-8-sig'), method='PUT',
                             headers={**headers, 'If-None-Match':'*', 'Content-Type':'text/csv'}), timeout=20):
            pass
    except HTTPError as error:
        if error.code != 412:
            raise
    url = cloud['url'] + '/ocs/v2.php/apps/files_sharing/api/v1/shares?format=json'
    existing = request(url + '&' + urlencode({'path':path}), headers=headers)['ocs']['data']
    for user in cfg['employees']:
        if not any(row['share_with'] == user for row in existing):
            request(url, {'path':path, 'shareType':0, 'shareWith':user, 'permissions':1}, form=True, headers=headers)


def publish(cfg):
    """Publish a live, read-only mini-program directory on the local WSO2 gateway."""
    base = cfg['publisher']
    # This isolated WSO2 distribution ships its own self-signed demonstration certificate.
    ctx = ssl._create_unverified_context()
    def api(path, data=None, authorization=None, form=False):
        return request(base + path, data, form=form, headers={'Authorization': authorization or bearer},
                       client=lambda req, timeout: urlopen(req, timeout=timeout, context=ctx))
    app = api('/client-registration/v0.17/register', {
        'clientName': 'MerchantDirectoryPublisher', 'owner': 'admin', 'grantType': 'password',
        'callbackUrl': '', 'saasApp': True}, basic('admin', 'admin'))
    token = api('/oauth2/token', {'grant_type':'password', 'username':'admin', 'password':'admin',
        'scope':'apim:api_create apim:api_view apim:api_publish apim:api_manage apim:api_import_export'},
        basic(app['clientId'], app['clientSecret']), True)
    bearer = 'Bearer ' + token['access_token']
    root = '/api/am/publisher/v4/apis'
    name = 'MerchantDirectory'
    existing = [row for row in api(root)['list'] if row['name'] == name]
    current = existing[0] if existing else api(root, {
        'name':name, 'version':'1.0.0', 'context':'/merchant-directory',
        'description':'查询已签约且小程序已上架的门店。',
        'policies':['Unlimited'], 'transport':['https'], 'type':'HTTP',
        'endpointConfig':{'endpoint_type':'http', 'production_endpoints':{'url':cfg['catalog']}},
        'operations':[{'target':'/stores', 'verb':'GET', 'authType':'None', 'throttlingPolicy':'Unlimited'}]})
    path = root + '/' + current['id']
    revisions = api(path + '/revisions')['list']
    rev = revisions[-1] if revisions else api(path + '/revisions', {'description':'商家目录'})
    if not rev.get('deploymentInfo'):
        api(path + '/deploy-revision?revisionId=' + rev['id'],
            [{'name':'Default','vhost':'localhost','displayOnDevportal':True}])
    if api(path)['lifeCycleStatus'] != 'PUBLISHED':
        api(root + '/change-lifecycle?action=Publish&apiId=' + current['id'], {})
    url = base.replace(':9443', ':8243') + '/merchant-directory/1.0.0/stores'
    with urlopen(url, context=ctx, timeout=10) as response:
        if not isinstance(json.load(response)['stores'], list):
            raise Unavailable('Unexpected directory result')


def main():
    config = json.loads(Path('/workspace/settings.json').read_text())

    def run(job):
        marker = Path('/initialized') / ('handbook-v2' if job == handbook else job.__name__)
        if marker.exists():
            return
        for attempt in range(100):
            try:
                job(config)
                marker.touch()
                print(job.__name__, 'ready', flush=True)
                return
            except (OSError, Unavailable, KeyError, ValueError) as error:
                print(job.__name__, type(error).__name__, getattr(error, 'code', ''), flush=True)
                time.sleep(30 if getattr(error, 'code', None) == 429 else 5)
        raise RuntimeError(f'{job.__name__} did not initialize')

    jobs = [handbook, tasks, files, publish]
    if (Path(__file__).parent / 'history/collaboration.py').is_file():
        from history.collaboration import history_files, history_pages
        jobs.extend([history_files, history_pages])
    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(run, jobs))


if __name__ == '__main__':
    main()
