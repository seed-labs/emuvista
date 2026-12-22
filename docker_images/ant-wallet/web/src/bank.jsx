import React, { useEffect, useState } from 'react';
import { Button, Card, Form, InputNumber, Select, Space, Tag } from 'antd';
import { money, newId, when } from './shared';

export function Banking({ data, run, busy }) {
  const [bank, set] = useState(),
    [action, choose] = useState('借呗');
  const [id, reset] = useState(newId);
  const send = (values) =>
    run('bank', values, (result) => {
      set(result);
      reset(newId());
    });
  const load = () => send({ action: '查询' });
  useEffect(() => {
    load();
  }, []);
  if (!bank)
    return (
      <Button loading={busy} onClick={load}>
        查询银行账户
      </Button>
    );
  const credit = Object.hasOwn(bank.available, action);
  const actions = [...Object.keys(bank.available), '信用卡还款', '转账到银行卡', '境外卡消费'];
  return (
    <>
      <h2>信用与银行服务</h2>
      <p>由隔离的 Apache Fineract 银行核心处理。所有额度、卡片、汇率和利息均为测试设定。</p>
      <Space wrap>
        {bank.cards.map((c) => (
          <Card key={c.product} size="small" title={c.label}>
            {c.currency} {money(c.balance)}
          </Card>
        ))}
      </Space>
      <p>云城信用卡 · 本期应还 ¥{money(bank.statement)}</p>
      <Select
        value={action}
        onChange={(v) => {
          choose(v);
          reset(newId());
        }}
        style={{ width: '100%' }}
        options={actions.map((value) => ({ value }))}
      />
      <Form
        key={action}
        layout="vertical"
        initialValues={{ months: 3, amount: 30 }}
        onFinish={(values) => send({ action, id, ...values, amount: Math.round(values.amount * 100) })}
      >
        {credit && (
          <>
            <p>可用额度 ¥{money(bank.available[action])} · 本次仿真免息</p>
            <Form.Item label="分期期数" name="months">
              <Select options={[3, 6, 12].map((value) => ({ value, label: value + ' 期' }))} />
            </Form.Item>
          </>
        )}
        {action === '转账到银行卡' && (
          <Form.Item name="recipient" label="收款人 · 云城银行" rules={[{ required: true }]}>
            <Select
              options={[data.actor, ...data.contacts].map((value) => ({ value, label: data.names[value] }))}
            />
          </Form.Item>
        )}
        {action === '境外卡消费' && <p>需绑定海湾银行境外卡，1 USD = 7.20 CNY，扣款向上取整至美分。</p>}
        {['花呗', '境外卡消费'].includes(action) && (
          <Form.Item name="shop" label="消费商户" rules={[{ required: true }]}>
            <Select options={data.shops.map((s) => ({ value: s.id, label: s.name }))} />
          </Form.Item>
        )}
        <Form.Item label="金额（人民币）" name="amount" rules={[{ required: true }]}>
          <InputNumber min={credit ? 1 : 0.01} max={10000} precision={2} />
        </Form.Item>
        <Space>
          <Button htmlType="submit" type="primary" loading={busy}>
            确认{action}
          </Button>
          <Button onClick={load} loading={busy}>
            刷新
          </Button>
        </Space>
      </Form>
      <h3>订单与还款计划</h3>
      {bank.orders.map((row) => (
        <article key={row.id}>
          <p>
            <b>
              {row.action} ¥{money(row.amount)}
            </b>
            　<Tag color="blue">{row.state === '待审核' ? row.approval : row.state}</Tag>
          </p>
          <small>
            {when(row.created)} · {row.id}
          </small>
          {row.debit && (
            <p>
              扣款 {row.currency} {money(row.debit)}
            </p>
          )}
          {(row.state === '办理中' || (row.state === '待审核' && row.approval === '生效')) && (
            <Button loading={busy} onClick={() => send({ action: '继续办理', id: row.id })}>
              继续办理
            </Button>
          )}
          {row.detail && (
            <>
              <p>
                贷款 #{row.detail.id} · 剩余应还 ¥{money(row.detail.balance)}
              </p>
              {row.detail.periods.map((p) => (
                <p key={p.date}>
                  {p.date}　¥{money(p.amount)}　
                  {p.amount > 0 && (
                    <Button
                      size="small"
                      loading={busy}
                      onClick={() =>
                        send({ action: '还款', id: newId(), original: row.id, amount: p.amount })
                      }
                    >
                      还本期
                    </Button>
                  )}
                </p>
              ))}
              {row.detail.balance > 0 && (
                <Button
                  loading={busy}
                  onClick={() =>
                    send({ action: '还款', id: newId(), original: row.id, amount: row.detail.balance })
                  }
                >
                  全部还清
                </Button>
              )}
            </>
          )}
        </article>
      ))}
    </>
  );
}
