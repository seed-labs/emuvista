"""Bind the company roster to native SeedEmu DSH devices on the office LAN."""

import json
import os
from pathlib import Path
import re
import secrets
import shutil

from dotenv import dotenv_values
from seedemu.core import Binding, Filter

from examples.H01_mini_internet_with_company import COMPANY_ASN
from examples.H01_mini_internet_with_company.mini_internet_with_company import address
from examples.H98_virtual_company import virtual_company as company
from examples.H98_virtual_company.history.install import employee_roster
from emuvista.services.AgentService import AgentApp, AgentService
from emuvista.services.AgentService.AgentTemplates import DATA, ENV_FILE, LOG, ROOT
from emuvista.services.ClockService import ClockService

HERE = Path(__file__).resolve().parent
AGENT = 'org.seedsecuritylabs.seedemu.meta.org.emuvista.agent.id'
MODEL_HOST = address('office', 78)
DUTIES = {
    'operations': '查看实际门店的营业资料，区分需要跟进的商户，协调运营和其他部门处理问题。',
    'engineering': '依据服务目录、同事需求和测试反馈安排开发、变更评审、测试与发布。不要编造测试证据。',
    'payments': '查看历史订单，选择尚未抽查的订单，记录检查依据、金额、结论和需跟进的问题。',
    'support': '查看实际咨询，结合客户问题和现有服务能力给出具体答复，必要时向相关部门求证。',
    'hr': '跟进官网招聘投递和材料归档，协调入职准备、培训、会议及办公设备。',
}


def workforce(people):
    """Select complete reporting lines from the same roster that HR imports."""
    teams = {
        'operations': ['CZ0001', 'CZ0002', 'CZ0003', 'CZ0004'],
        'engineering': ['CZ0007', 'CZ0008', 'CZ0009', 'CZ0010'],
        'payments': ['CZ0013', 'CZ0014', 'CZ0015'],
        'support': ['CZ0018', 'CZ0019', 'CZ0020', 'CZ0021'],
        'hr': ['CZ0036', 'CZ0037', 'CZ0038'],
    }
    roster = {person['id']: person for person in employee_roster(people)}
    members = []
    for team, ids in teams.items():
        for key in ids:
            person = roster[key]
            members.append({
                'id': key.lower(), 'name': person['lastName'] + person['firstName'],
                'title': person['designation'], 'department': person['department'],
                'email': person['email'], 'team': team,
                'address': address('office', 80 + len(members)),
                'manager': (person['reportsTo'] or '').lower() or None,
            })
    ids = {m['id'] for m in members}
    if any(p['manager'] and p['manager'] not in ids for p in members):
        raise ValueError('Missing manager in workforce')
    return members


def persona(member, people, token):
    manager = next((p for p in people if p['id'] == member['manager']), None)
    reports = [p['name'] for p in people if p['manager'] == member['id']]
    instructions = (
        '你在蚂蚁集团负责支付宝相关业务，使用中文办公。先阅读 office Skill，遵守其中的北京时间作息。上班时查看自己的工作台，'
        '据实安排工作，查看最近记录以免重复。根据需要给同事写邮件、安排会议、向上级汇报或设置跟进提醒。'
        '处理经办事项时优先关注等待最久的单据，缺少依据就联系提交人。工作只能通过 office Skill 办理。'
        '没有需要推进的业务时等待下一次通知。'
    )
    if reports:
        instructions += '你负责带领下属，分配工作、审批和跟进进度。'
        if member['team'] == 'support':
            instructions += '将新咨询分派给客服专员。'
    return {
        'id': member['id'], 'name': member['name'], 'mode': 'resident',
        'background': f"{member['department']}的{member['title']}。{DUTIES[member['team']]}",
        'relationships': {'直属上级': manager['name'] if manager else '管理层', '直接下属': reports},
        'accounts': {'office': {'id': member['id'], 'token': token}},
        'instructions': instructions,
    }


class Residents:
    def __init__(self):
        self.people = workforce(json.loads((company.HERE / 'initial_data/organization/employees.json').read_text()))
        self.keys = {p['id']: secrets.token_urlsafe(32) for p in self.people}
        # Use one complete provider configuration. Don't mix a custom endpoint
        # with a different project's API key.
        if os.getenv('LLM_BASE_URL'):
            settings = os.environ
            self.env_file = None
        else:
            self.env_file = HERE / '.env'
            if not self.env_file.is_file():
                self.env_file = HERE.parent / 'E99_virtual_world_with_agents/.env'
            settings = dotenv_values(self.env_file, interpolate=False)
        self.key_defined = bool(settings.get('LLM_API_KEY'))
        self.model = settings.get('LLM_MODEL')
        self.upstream = (settings.get('LLM_BASE_URL') or '').rstrip('/')
        if not self.model or not self.upstream:
            raise ValueError('Set LLM_MODEL and LLM_BASE_URL in E98 .env, E99 .env or the shell before compiling')
        if not re.fullmatch(r'https?://[a-zA-Z0-9._-]+(:[0-9]+)?(/[a-zA-Z0-9._~/-]*)?', self.upstream):
            raise ValueError('Expected an HTTP(S) LLM_BASE_URL without credentials, query or fragment')
        print('DSH model configuration:', self.env_file or 'shell', flush=True)

    def application_rules(self):
        return [f'-s {person["address"]} -d {company.COMMERCE_IP} -p tcp --dport 8091'
                for person in self.people]

    def getAgentTools(self):
        return AgentApp('office', HERE / 'tools/office', skill='skills/office',
                        configuration={'company': {'url': f'http://{company.COMMERCE_IP}:8091/staff-agent'}},
                        notifications={'entrypoint': 'notify.mjs'})

    def bind(self, emu):
        # AgentService mounts this file inside each workstation. Keep the upstream
        # provider configuration exclusively on the model relay.
        agents = AgentService(HERE / 'staff-model.env')
        clock = ClockService()
        clock.install('agent_clock')
        emu.addLayer(clock)
        agents.setClock(clock).addToolsFrom(self)
        campus = emu.getLayer('Base').getAutonomousSystem(COMPANY_ASN)

        def bind(vnode, ip):
            device = campus.createHost(vnode).joinNetwork('office', address=ip)
            emu.addBinding(Binding(vnode, filter=Filter(asn=COMPANY_ASN, nodeName='^' + vnode + '$')))
            return device

        bind('agent_clock', address('office', 79))
        for person in self.people:
            identity = persona(person, self.people, self.keys[person['id']])
            worker = agents.createagent(identity, framework='dsh').setTools(['office'])
            worker.setDisplayName(f"{person['id'].upper()} {person['name']}")
            device = bind(worker.vnode, person['address'])
            device.appendStartCommand(f'chown node:node {LOG}')
        emu.addLayer(agents)

    def install(self, output, project):
        services = project['services']
        api = services['company-commerce-api']
        records = next(Path(v.split(':')[0]) for v in api['volumes'] if v.endswith(':/records'))
        agents = records.parent / 'agents'
        agents.mkdir(mode=0o700, exist_ok=True)
        commerce = output / 'company-commerce'
        for filename in ('workforce.py', 'workforce.sql'):
            shutil.copyfile(HERE / filename, commerce / filename)
        (commerce / 'workforce.json').write_text(json.dumps(self.people, ensure_ascii=False, indent=2))
        keys = commerce / 'employee-keys.json'
        keys.touch(mode=0o600)
        keys.write_text(json.dumps(self.keys))
        self.install_model_route(output, project)
        devices = {s['labels'][AGENT]: s for s in services.values() if AGENT in s.get('labels', {})}
        if devices.keys() != self.keys.keys():
            raise ValueError('DSH workstations do not match the employee directory')
        for identity, service in devices.items():
            directory = agents / identity
            directory.mkdir(mode=0o700, exist_ok=True)
            state, log = directory / 'state', directory / 'agent.log'
            state.mkdir(mode=0o700, exist_ok=True)
            if not log.exists():
                log.touch(mode=0o644)
            service.setdefault('volumes', []).extend([f'{state}:{DATA}', f'{log}:{LOG}'])
            service['depends_on'] = {
                'hnode_164_agent_clock': {'condition': 'service_healthy'},
                'company-commerce-api': {'condition': 'service_healthy'},
                'company-commerce-initialize': {'condition': 'service_completed_successfully'},
                'company-staff-model': {'condition': 'service_healthy'},
            }
            service.setdefault('environment', []).extend([
                f'LLM_BASE_URL=http://{MODEL_HOST}:8098/v1', 'LLM_MODEL=' + self.model,
            ])
            service['restart'] = 'unless-stopped'
            service['healthcheck'] = {'test': ['CMD', 'pgrep', '-f',
                                              f'^/usr/local/bin/node --env-file={ENV_FILE} {ROOT}/framework/main.mjs'],
                                      'interval': '30s', 'timeout': '5s', 'retries': 3, 'start_period': '60s'}

    def install_model_route(self, output, project):
        # H98 has no internet egress. Only this relay has a Docker uplink. It
        # accepts one inference method from the office devices, never arbitrary URLs.
        template = (Path(__file__).with_name('staff-model.conf')).read_text()
        allow = '\n    '.join('allow ' + p['address'] + ';' for p in self.people)
        conf = template.replace('@HOST@', MODEL_HOST).replace('@ALLOW@', allow)
        conf = conf.replace('@UPSTREAM@', self.upstream)
        (output / 'staff-model.conf.template').write_text(conf)
        project['networks']['staff_uplink'] = {}
        proxy = {
            'image': 'nginx:stable-alpine', 'restart': 'unless-stopped',
            'networks': {'net_164_office': {'ipv4_address': MODEL_HOST}, 'staff_uplink': {'gw_priority': 1}},
            'volumes': ['./staff-model.conf.template:/etc/nginx/templates/default.conf.template:ro'],
            'environment': {'NGINX_ENVSUBST_FILTER': '^LLM_API_KEY$'},
            'healthcheck': {'test': ['CMD', 'wget', '-q', '-O', '/dev/null', f'http://{MODEL_HOST}:8098/ready'],
                            'interval': '5s', 'timeout': '3s', 'retries': 12},
        }
        if self.env_file:
            proxy['env_file'] = [str(self.env_file)]
            if not self.key_defined:
                proxy['environment']['LLM_API_KEY'] = ''
        else:
            proxy['environment']['LLM_API_KEY'] = '${LLM_API_KEY:-}'
        project['services']['company-staff-model'] = proxy
