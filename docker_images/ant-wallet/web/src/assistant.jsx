import React, { useState } from 'react';
import { Alert, Button, Card, Empty, Input, Space, Tag } from 'antd';
import { Dialogue } from './dialogue';
import { money, when } from './shared';

export function Assistant({ data, run, busy, open }) {
  const [session, update] = useState(data.assistant);
  const query = session.history[0]?.prompt || '';
  const navigate = (mode, initial) => open({ mode, initial });
  return (
    <>
      <Dialogue
        title="钱包助手"
        data={session}
        ask={(prompt) => run('assistant', { prompt }, update)}
        busy={busy}
      />
      {query && (
        <Card size="small" title="钱包操作 · 由本人确认">
          {/账单|消费|支出|收入/.test(query) &&
            data.payments.slice(0, 5).map((p) => (
              <p key={p.id}>
                <Button type="link" onClick={() => open({ mode: 'receipt', item: p })}>
                  {p.description} ¥{money(p.amount)}
                </Button>
              </p>
            ))}
          <Space wrap>
            {/转账/.test(query) && <Button onClick={() => navigate('transfer')}>填写待确认转账</Button>}
            {/付款|支付|点单/.test(query) &&
              data.shops.map((s) => (
                <Button key={s.id} onClick={() => open({ mode: 'sale', method: 'AI 付', item: s })}>
                  {s.name} · 去确认
                </Button>
              ))}
            {/水费|电费|燃气|缴费/.test(query) && (
              <Button onClick={() => navigate('life', '日常缴费')}>查看缴费账单</Button>
            )}
            {/医保|挂号|门诊/.test(query) && (
              <Button onClick={() => navigate('life', '市民服务')}>预约挂号</Button>
            )}
            {/借款|还款|花呗|银行/.test(query) && <Button onClick={() => navigate('bank')}>银行服务</Button>}
            <Button onClick={() => navigate('account')}>账户与授权</Button>
            <Button onClick={() => open({ mode: 'support', question: query })}>转人工</Button>
          </Space>
        </Card>
      )}
    </>
  );
}

export function Inbox({ data, run, busy }) {
  const following = data.life?.preferences.some((r) => r.category === '关注');
  return (
    <>
      <h2>消息与生活号</h2>
      <Space wrap>
        <Button loading={busy} onClick={() => run('read')}>
          全部已读
        </Button>
        {data.life && (
          <Button onClick={() => run('life', { action: '偏好', category: '关注', item: '云城生活号' })}>
            {following ? '取消关注' : '关注'}云城生活号
          </Button>
        )}
      </Space>
      {following &&
        data.articles.map((r) => (
          <article key={r.id}>
            <h3>云城生活号 · {r.title}</h3>
            <p>{r.details.正文}</p>
          </article>
        ))}
      {!data.messages.length && <Empty description="暂无个人消息" />}
      {data.messages.map((m) => (
        <article key={m.id}>
          <p>
            <Tag color={m.opened ? 'default' : 'blue'}>{m.channel}</Tag>
            {m.subject}
          </p>
          <small>
            {when(m.created)}　{m.reference}
          </small>
        </article>
      ))}
    </>
  );
}

export function MiniPrograms({ data, open, run }) {
  const [search, change] = useState('');
  const saved = (id) => data.life.preferences.some((p) => p.category === '收藏' && p.item === id);
  const results = data.shops
    .filter((s) => (s.app + s.name + s.category).includes(search.trim()))
    .sort((a, b) => Number(saved(b.id)) - Number(saved(a.id)));
  return (
    <section className="panel">
      <h2>附近小程序</h2>
      <Input.Search
        allowClear
        placeholder="搜索小程序或门店"
        value={search}
        onChange={(e) => change(e.target.value)}
      />
      {results.map((s) => (
        <div className="row" key={s.id}>
          <button style={{ textAlign: 'left' }} onClick={() => open({ mode: 'sale', item: s })}>
            <b>{s.name}</b>
            <small>{s.app} · 去付款 →</small>
          </button>
          <Button
            className="push"
            type="link"
            onClick={() => run('life', { action: '偏好', item: s.id, category: '收藏' })}
          >
            {saved(s.id) ? '取消收藏' : '收藏'}
          </Button>
        </div>
      ))}
      {!results.length && <Alert message="未找到匹配的已上架应用" />}
      <Button block type="dashed" onClick={() => open({ mode: 'code' })}>
        输入收款码
      </Button>
    </section>
  );
}
