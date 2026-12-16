import React from 'react';
import { Button, Empty, Form, Input, InputNumber, QRCode, Space, Tag } from 'antd';
import { money, when, newId } from './shared';

export function PaymentCode({ data, run, busy, refresh }) {
  const personal = data.kind === 'personal';
  const code = data.codes[0];
  const act = (operation, values = {}) => run('code', { operation, ...values });
  return (
    <>
      <h2>{personal ? '付款码' : '门店收银台'}</h2>
      <p>仅支持仿真账户。收银员录入付款码并发起收款后，仍需顾客在钱包中确认。</p>
      {personal ? (
        <>
          {!code && (
            <Button type="primary" loading={busy} onClick={() => act('出码')}>
              生成五分钟付款码
            </Button>
          )}
          {code && (
            <div className="receive">
              <QRCode value={'emuvista://pay/' + code.code} />
              <b>{code.code}</b>
              <small>{when(code.expires)} 前有效</small>
              {code.shop && (
                <>
                  <p>
                    {data.names[code.shop]}　¥{money(code.amount)}
                  </p>
                  <Space>
                    {['拒绝', '付款'].map((op) => (
                      <Button
                        key={op}
                        loading={busy}
                        type={op === '付款' ? 'primary' : 'default'}
                        onClick={() => act(op, { code: code.code })}
                      >
                        {op}
                      </Button>
                    ))}
                  </Space>
                </>
              )}
            </div>
          )}
        </>
      ) : (
        <>
          <Form
            layout="vertical"
            onFinish={(v) =>
              act('收款', {
                code: v.code.trim().replace('emuvista://pay/', ''),
                amount: Math.round(v.amount * 100),
              })
            }
          >
            <Form.Item label="仿真付款码" name="code" rules={[{ required: true }]}>
              <Input maxLength={32} />
            </Form.Item>
            <Form.Item label="收款金额" name="amount" rules={[{ required: true }]}>
              <InputNumber min={0.01} precision={2} max={10000} />
            </Form.Item>
            <Button loading={busy} type="primary" htmlType="submit">
              发起收款
            </Button>
          </Form>
          {data.codes.map((c) => (
            <p key={c.sale}>
              待顾客确认 · ¥{money(c.amount)} · {c.sale}
            </p>
          ))}
        </>
      )}
      <Button style={{ marginTop: 18 }} onClick={refresh}>
        刷新收款状态
      </Button>
    </>
  );
}

export function Rewards({ data, run, busy }) {
  return (
    <>
      <h2>会员与卡包 · {data.total} 积分</h2>
      <p>商家消费每满一元累计一分，退款后按实付金额重新计算。</p>
      {data.offers.map((item) => (
        <article key={item.id}>
          <h3>{item.title}</h3>
          <p>{item.details.活动规则}</p>
          <Button
            loading={busy}
            onClick={() => run('request', { id: newId(), kind: 'award', product: item.id })}
            disabled={data.awards.some((a) => a.campaignId === item.id)}
          >
            领取{item.details.类型}
          </Button>
        </article>
      ))}
      <h3>我的权益</h3>
      {!data.awards.length && <Empty description="暂无权益" />}
      {data.awards.map((a) => (
        <p key={a.id}>
          {a.type} · {a.title} × {a.quantity}　<Tag>{a.status}</Tag>
          {a.active !== '已发布' && <Tag>活动已结束</Tag>}
        </p>
      ))}
      <h3>消费积分明细</h3>
      {data.points.map((p) => (
        <p key={p.id}>
          {when(p.created)}　{p.description} · {p.points} 分
        </p>
      ))}
    </>
  );
}
