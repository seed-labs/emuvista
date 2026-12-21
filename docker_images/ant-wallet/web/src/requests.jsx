import React, { useState } from 'react';
import { Button, Empty, Form, InputNumber, Select, Space, Tabs, Tag, Typography } from 'antd';
import { money, newId, when } from './shared';

function AmountForm({ run, busy, kind, item, data, close }) {
  const [id, reset] = useState(newId);
  const personal = data.kind === 'personal';
  const label = { cash: '余额调拨', invoice: '申请电子发票', split: '分账申请' }[kind];
  const amounts = data.requests.filter(
    (r) =>
      r.kind === kind &&
      r.details.原交易 === item?.id &&
      !['已退回', '已冲红', '失败', '入账中', '已入账'].includes(r.status),
  );
  const available = item
    ? item.amount -
      data.payments
        .filter((p) => p.original === item.id && !['declined', 'failed'].includes(p.status))
        .reduce((n, p) => n + p.amount, 0) -
      amounts.reduce((n, r) => n + r.details.金额, 0)
    : 0;
  return (
    <Form
      layout="vertical"
      initialValues={{
        direction: personal ? '充值' : '提现',
        amount: item ? Math.max(0, available) / 100 : 10,
      }}
      onFinish={(v) =>
        run('request', { id, kind, original: item?.id, ...v, amount: Math.round(v.amount * 100) }, () => {
          reset(newId());
          close?.();
        })
      }
    >
      <h3>{label}</h3>
      {item && (
        <p>
          {item.description} · 可申请 ¥{money(available)}
        </p>
      )}
      {kind === 'invoice' && <p>抬头　{data.names[data.actor]}</p>}
      {kind === 'split' && (
        <Form.Item name="recipient" label="分账接收方" rules={[{ required: true }]}>
          <Select
            options={Object.keys(data.names)
              .filter((k) => k !== data.actor)
              .map((value) => ({ value, label: data.names[value] }))}
          />
        </Form.Item>
      )}
      {kind === 'cash' && (
        <>
          {personal && <p>使用已生效的云城银行仿真储蓄卡</p>}
          <Form.Item name="direction" label="业务类型">
            <Select options={(personal ? ['充值', '提现'] : ['提现']).map((value) => ({ value }))} />
          </Form.Item>
        </>
      )}
      <Form.Item name="amount" label="申请金额（元）" rules={[{ required: true }]}>
        <InputNumber
          precision={2}
          min={0.01}
          max={item ? Math.max(0, available) / 100 : 10000}
          style={{ width: '100%' }}
        />
      </Form.Item>
      <Button htmlType="submit" type="primary" disabled={!!item && available <= 0} loading={busy}>
        提交财务处理
      </Button>
    </Form>
  );
}

function History({ data, run, busy }) {
  return data.requests.length ? (
    data.requests.map((row) => (
      <article key={row.id}>
        <h3>
          #{row.id} {row.title} <Tag color="blue">{row.status}</Tag>
        </h3>
        <small>
          {when(row.updated)} ·{' '}
          {Object.entries(row.details)
            .map(([k, v]) => k + ' ' + (k === '金额' ? '¥' + money(v) : v))
            .join(' · ')}
        </small>
        {row.payment && <small>账本流水 {row.payment}</small>}
        {['fee', 'invoice'].includes(row.kind) && row.status === '已开票' && (
          <Typography.Paragraph copyable>
            仿真电子发票 FP-{row.id}　{row.details.发票抬头}　¥{money(row.details.金额)}　消费流水{' '}
            {row.details.原交易}
          </Typography.Paragraph>
        )}
        {((row.kind === 'account' && ['待审批', '生效'].includes(row.status)) ||
          (row.kind === 'appeal' && row.status === '已挂失')) && (
          <Button loading={busy} onClick={() => run('change', { task: row.id })}>
            {row.kind === 'appeal'
              ? '申诉并申请恢复'
              : row.status === '待审批'
                ? '撤回申请'
                : row.details.类型 === '仿真卡关联'
                  ? '解除绑定'
                  : '撤销授权'}
          </Button>
        )}
      </article>
    ))
  ) : (
    <Empty description="暂无申请" />
  );
}

export function Requests(props) {
  const { data, run, busy, kind } = props;
  const personal = data.kind === 'personal';
  const [tab, select] = useState(props.support ? 'history' : personal ? 'account' : 'cash');
  if (kind) return <AmountForm {...props} />;
  const submit = (kind, values = {}) =>
    run('request', { id: newId(), kind, ...values }, () => select('history'));
  function grant(category, items) {
    return (
      <>
        <h3>{category}</h3>
        <Space wrap>
          {[...new Set(items)].map((institution) => {
            const current = data.requests.find(
              (r) =>
                r.kind === 'account' &&
                ['待审批', '生效'].includes(r.status) &&
                r.details.类型 === category &&
                r.details.机构 === institution,
            );
            return (
              <Button
                key={institution}
                loading={busy}
                onClick={() => (current ? select('history') : submit('account', { category, institution }))}
              >
                {institution}　{current?.status || '申请'}
              </Button>
            );
          })}
        </Space>
      </>
    );
  }
  const items = [];
  if (personal)
    items.push({
      key: 'account',
      label: '账户与授权',
      children: (
        <>
          <p>
            {data.names[data.actor]} · 仿真实名已认证 · {data.frozen ? '已暂停交易' : '正常'}
          </p>
          {grant('仿真卡关联', data.cards)}
          {grant('扣款协议', data.mandates)}
          {grant('第三方授权', [
            data.credit,
            ...data.shops.map((s) => s.app),
            ...data.services.map((s) => s.details.机构),
          ])}
        </>
      ),
    });
  items.push({
    key: 'cash',
    label: personal ? '充值提现' : '提现',
    children: <AmountForm {...props} kind="cash" close={() => select('history')} />,
  });
  if (personal)
    items.push({
      key: 'catalog',
      label: '合作服务',
      children: (
        <>
          {data.services.map((r) => (
            <article key={r.id}>
              <h3>{r.title}</h3>
              <p>
                {r.details.机构} · {r.details.授权事项}
              </p>
              <Button loading={busy} onClick={() => submit('external', { product: r.id })}>
                提交办理
              </Button>
            </article>
          ))}
          {data.offers.map((r) => (
            <article key={r.id}>
              <h3>{r.title}</h3>
              <p>{r.details.活动规则}</p>
              <Button loading={busy} onClick={() => submit('award', { product: r.id })}>
                领取{r.details.类型}
              </Button>
            </article>
          ))}
          {!data.services.length && !data.offers.length && <Empty description="暂无已发布的服务或活动" />}
        </>
      ),
    });
  items.push({ key: 'history', label: '办理进度', children: <History {...props} /> });
  return (
    <>
      <h2>{props.support ? '挂失与申诉' : '账户服务'}</h2>
      <Tabs activeKey={tab} onChange={select} items={props.support ? items.slice(-1) : items} />
      <p>提交后可在办理进度中查看处理结果，挂失经复核后生效。</p>
      <Space>
        <Button danger disabled={data.frozen} loading={busy} onClick={() => submit('appeal')}>
          申请挂失
        </Button>
        <Button onClick={props.refresh}>刷新进度</Button>
      </Space>
    </>
  );
}
