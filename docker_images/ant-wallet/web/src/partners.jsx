import React, { useState } from 'react';
import { Button, Card, Empty, Form, Input, InputNumber, Select, Space, Tag } from 'antd';
import { money, when } from './shared';

const options = (items) => items.map((value) => ({ value }));
function Entry({ name, label, children }) {
  return (
    <Form.Item label={label} name={name} rules={[{ required: true, message: '请填写' + label }]}>
      {children || <Input maxLength={32} />}
    </Form.Item>
  );
}

function Application({ app, act, data, busy }) {
  const [result, show] = useState();
  return (
    <Card size="small" title={app.name} extra={<Tag>{app.category}</Tag>}>
      <small>{app.id}</small>
      <Form
        layout="vertical"
        initialValues={{ capability: app.capability }}
        onFinish={(v) => act('capability', { app: app.id, ...v }, () => show(null))}
      >
        <Entry name="capability" label="申请能力">
          <Select options={options(data.capabilities)} />
        </Entry>
        <Space wrap>
          <Button htmlType="submit" loading={busy}>
            保存能力申请
          </Button>
          <Button
            disabled={!app.capability}
            onClick={() => act('trial', { app: app.id }, (v) => show(v.result))}
            loading={busy}
          >
            试用{app.capability}接口
          </Button>
        </Space>
      </Form>
      {result && (
        <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
          {JSON.stringify(result, null, 2)}
        </pre>
      )}
      {app.trial && (
        <Form
          layout="inline"
          style={{ marginBlock: 16 }}
          onFinish={(v) => act('submit', { app: app.id, ...v })}
        >
          <Entry name="version" label="版本">
            <Input maxLength={20} placeholder="1.0.0" style={{ width: 100 }} />
          </Entry>
          <Button type="primary" htmlType="submit" loading={busy}>
            提交审核
          </Button>
        </Form>
      )}
      {app.versions.map((v) => (
        <p key={v.id}>
          #{v.id}　{v.version}　<Tag color="blue">{v.status}</Tag>
          {when(v.updated)}
        </p>
      ))}
    </Card>
  );
}

export function PartnerPanel({ data, run, busy, developer = false }) {
  const [key, select] = useState();
  const stores = data.merchants.filter((s) => !developer || s.permissions.includes('应用管理'));
  const store = stores.find((s) => s.id === key) || stores[0];
  const act = (action, values, done) => run('platform/' + action, { store: store?.id, ...values }, done);
  const join = data.cooperation[0];
  return (
    <section className="panel">
      {!developer && data.actor === 'provider' && (
        <>
          <h2>服务商合作</h2>
          <p>{join ? '申请 #' + join.id + ' · ' + join.status : '完成合作审批后，商户可授予维护权限。'}</p>
          {!data.qualified && join?.status !== '待审批' && (
            <Button loading={busy} onClick={() => act('join')}>
              申请合作
            </Button>
          )}
        </>
      )}
      <h2>{developer ? '应用中心' : '门店经营'}</h2>
      {store ? (
        <div key={store.id}>
          <Select
            style={{ width: '100%' }}
            value={store.id}
            onChange={select}
            options={stores.map((s) => ({ value: s.id, label: s.name }))}
          />
          {!developer && store.outlet && (
            <>
              <h3>门店与收款</h3>
              <Form layout="vertical" initialValues={store.outlet} onFinish={(v) => act('outlet', v)}>
                <Entry name="branch" label="门店名称" />
                <Entry name="clerk" label="仿真店员">
                  <Input maxLength={20} />
                </Entry>
                <Entry name="channel" label="收款渠道">
                  <Select options={options(data.channels)} />
                </Entry>
                <Button htmlType="submit" loading={busy}>
                  保存门店
                </Button>
              </Form>
            </>
          )}
          {!developer && store.coupons && (
            <>
              <h3>营销活动</h3>
              <Form
                layout="vertical"
                initialValues={{ title: store.name + '到店券', quantity: 20, discount: 2 }}
                onFinish={(v) =>
                  act('coupon', { ...v, discount: undefined, amount: Math.round(v.discount * 100) })
                }
              >
                <Entry name="title" label="券名称" />
                <Space wrap>
                  <Entry name="discount" label="面额（元）">
                    <InputNumber min={0.01} precision={2} />
                  </Entry>
                  <Entry name="quantity" label="数量">
                    <InputNumber min={1} precision={0} />
                  </Entry>
                </Space>
                <Button htmlType="submit" loading={busy}>
                  提交运营发布
                </Button>
              </Form>
              {store.coupons.map((c) => (
                <p key={c.id}>
                  #{c.id} {c.title} · ¥{money(c.discount)}　{c.status}
                </p>
              ))}
            </>
          )}
          {!developer && store.apps && (
            <p>
              <a href="/open/console/">管理应用与版本 →</a>
            </p>
          )}
          {developer && (
            <>
              <h3>创建应用</h3>
              <Form
                layout="vertical"
                initialValues={{ category: '小程序' }}
                onFinish={(v) => act('register', v)}
              >
                <Entry name="name" label="应用名称" />
                <Entry name="category" label="应用类型">
                  <Select options={options(['小程序', '第三方应用'])} />
                </Entry>
                <Button type="primary" htmlType="submit" loading={busy}>
                  创建应用
                </Button>
              </Form>
              <h3>能力与版本</h3>
              {store.apps.map((a) => (
                <Application key={a.id} app={a} {...{ act, data, busy }} />
              ))}
            </>
          )}
        </div>
      ) : (
        <Empty description="请先完成商户签约或获得应用委托" />
      )}
      {developer && (
        <>
          <h3>沙箱调用记录</h3>
          {data.calls.map((c) => (
            <p key={c.id}>
              #{c.id} {c.method} · HTTP {c.result} · {when(c.created)}
            </p>
          ))}
        </>
      )}
    </section>
  );
}

export function Statement({ data }) {
  const [day, date] = useState('');
  const rows = data.payments.filter(
    (r) =>
      !day ||
      new Date(Date.parse(r.created.replace(' ', 'T') + 'Z') + 28800000).toISOString().startsWith(day),
  );
  const total = (kind) =>
    rows.filter((r) => r.kind === kind && r.status === 'paid').reduce((v, r) => v + r.amount, 0);
  const csv = [
    ['流水号', 'UTC时间', '类型', '金额（元）', '状态', '原交易', '批次'],
    ...rows.map((r) => [r.id, r.created, r.kind, (r.amount / 100).toFixed(2), r.status, r.original, r.batch]),
  ]
    .map((r) => r.join(','))
    .join('\r\n');
  return (
    <section className="panel">
      <h2>经营与对账</h2>
      <Input aria-label="经营日期" type="date" value={day} onChange={(e) => date(e.target.value)} />
      <p>
        收款 ¥{money(total('sale'))} · 退款 ¥{money(total('refund'))} · 分账 ¥{money(total('split'))}
      </p>
      {data.orders.map((o) => (
        <p key={o.id}>
          {o.action} · {o.state} · ¥{money(o.amount)}
          <small>{o.id}</small>
        </p>
      ))}
      <a
        href={'data:text/csv;charset=utf-8,' + encodeURIComponent('\ufeff' + csv)}
        download={'商家账单-' + (day || '全部') + '.csv'}
      >
        下载商家账单
      </a>
    </section>
  );
}
