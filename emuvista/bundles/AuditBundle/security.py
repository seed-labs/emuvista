"""Provision the security sensor's dashboard on the existing management Grafana."""

import json

import yaml


DATASOURCE = {'type': 'loki', 'uid': 'company-audit'}
STREAM = '{job="company_security"}'


def dashboard():
    # Extract only the dimensions needed by each metric. Individual client IDs
    # belong in the event details, never in time series or permanent labels.
    events = STREAM + ' | json event="event"'
    web = events + ', source="source", action="action" | event="http"'
    blocked = web + ' | action=~"block|limit"'
    alerts = events + ', severity="severity" | event="alert"'
    drops = events + ', source="source", packets="count" | event="firewall" | unwrap packets'
    vpn = events + ', active="count" | event="vpn" | unwrap active'
    panels = []

    def panel(kind, title, position, expression, legend='', **options):
        x, y, w, h = position
        target = {'refId': 'A', 'datasource': DATASOURCE, 'expr': expression,
                  'queryType': 'instant' if kind == 'stat' else 'range',
                  'legendFormat': legend, 'editorMode': 'code'}
        panels.append({'id': len(panels) + 1, 'type': kind, 'title': title,
                       'gridPos': dict(x=x, y=y, w=w, h=h), 'datasource': DATASOURCE,
                       'targets': [target], 'options': options})

    def total(selector):
        return f'sum(count_over_time({selector} | __error__="" [$__range])) or vector(0)'

    def trend(selector, group):
        return f'sum by ({group}) (count_over_time({selector} | __error__="" [1m]))'

    panel('stat', 'Web 请求', (0, 0, 5, 4), total(web))
    panel('stat', '拦截与限流', (5, 0, 5, 4), total(blocked))
    panel('stat', '安全告警', (10, 0, 5, 4), total(alerts))
    panel('stat', 'VPN 在线连接', (15, 0, 5, 4),
          f'max(last_over_time({vpn} | __error__="" [2m]))')
    panel('stat', '探针心跳 · 近 2 分钟', (20, 0, 4, 4),
          f'sum(count_over_time({events} | event="heartbeat" | __error__="" [2m])) or vector(0)')
    panel('timeseries', '官网与钱包 · 每分钟请求', (0, 4, 12, 8), trend(web, 'source'), '{{source}}')
    panel('timeseries', 'Web 防护 · 每分钟处置', (12, 4, 12, 8), trend(blocked, 'action'), '{{action}}')
    panel('timeseries', '防火墙 · 每分钟丢包', (0, 12, 12, 8),
          f'sum by (source) (sum_over_time({drops} | __error__="" [1m]))', '{{source}}')
    panel('timeseries', '告警等级 · 每分钟告警', (12, 12, 12, 8), trend(alerts, 'severity'), '{{severity}}')
    panel('logs', '最近告警与 Web 拦截', (0, 20, 24, 10),
          events + ', action="action" | event=~"alert|http" | event="alert" or action=~"block|limit" | __error__=""',
          showTime=True, enableLogDetails=True, wrapLogMessage=True, sortOrder='Descending')
    return {'uid': 'company-security', 'title': '网络安全概览', 'schemaVersion': 39,
            'description': '前三项统计所选时段，VPN 取最近两分钟内的最新上报。探针每 15 秒发送一次心跳。',
            'timezone': 'Asia/Shanghai', 'time': {'from': 'now-1h', 'to': 'now'},
            'refresh': '30s', 'panels': panels}


def provision_dashboard(grafana):
    # The Grafana data directory is a persistent bind mount. Keep provisioned
    # content outside it so the same image works with fresh and existing state.
    directory = '/etc/grafana/company-dashboards'
    provider = '/etc/grafana/provisioning/dashboards/company.yaml'
    dashboard_path = directory + '/security.json'
    grafana.setFile(provider, yaml.safe_dump({
        'apiVersion': 1,
        'providers': [{'name': 'company-security', 'type': 'file', 'options': {'path': directory}}],
    }))
    grafana.setFile(dashboard_path, json.dumps(dashboard(), ensure_ascii=False, indent=2))
    return provider, dashboard_path
