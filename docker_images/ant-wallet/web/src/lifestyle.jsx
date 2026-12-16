import React, { useState } from 'react';
import { App, Button, Card, Empty, Flex, Form, InputNumber, QRCode, Select, Space, Tabs, Tag } from 'antd';
import { money, newId, when } from './shared';

function Order({ row, life, actor, send, busy, names }) {
  const { id, action, state, other, item } = row;
  const buttons = [];
  if (state === '处理中' && actor === row.actor) buttons.push('核实');
  if (state === '待领取') buttons.push(actor === other ? '领取红包' : '退回红包');
  if (state === '待付款') buttons.push(actor === other ? '支付AA' : '撤销AA');
  if (state === '待取餐') buttons.push('确认取餐', '取消订单');
  if (state === '已预约') buttons.push('取消订单');
  if (state === '待缴费') buttons.push('门诊缴费', '取消订单');
  if (state === '已缴费') buttons.push('退号');
  if (state === '持有中') buttons.push('赎回');
  if (state === '保障中') buttons.push('理赔申请');
  if (state === '使用中') buttons.push('归还');
  if (action === '理赔申请' && row.decision === '生效' && state === '已完成') buttons.push('领取赔款');
  if (
    action === '公交乘车' &&
    state === '已完成' &&
    !life.orders.some((r) => r.parent === id && r.action === '领取能量')
  )
    buttons.push('领取能量');
  return (
    <article>
      <h3>
        {action} {row.amount > 0 ? '¥' + money(row.amount) : ''}　<Tag color="blue">{state}</Tag>
      </h3>
      <p>
        {names[row.actor]} · {names[item] || item}
        {row.decision ? ' · 审批结果 ' + row.decision : ''}
      </p>
      {row.income !== undefined && <p>仿真累计收益 ¥{money(row.income)}</p>}
      <small>
        {when(row.created)}　{id}
      </small>
      {row.parent && <small>原订单 {row.parent}</small>}
      <Space wrap style={{ marginBlock: 12 }}>
        {buttons.map((a) => (
          <Button
            key={a}
            loading={busy}
            onClick={() => send(a, { parent: id }, a === '门诊缴费' ? '¥15.00' : item)}
          >
            {a}
          </Button>
        ))}
      </Space>
    </article>
  );
}

function Amount({ label, items, send, busy }) {
  return (
    <Form
      layout="inline"
      style={{ marginBlock: 12, gap: 8 }}
      initialValues={{ amount: 10, item: items[0]?.value }}
      onFinish={(v) => send(label, { item: v.item, amount: Math.round(v.amount * 100) }, '¥' + v.amount)}
    >
      <Form.Item name="item" rules={[{ required: true }]}>
        <Select style={{ minWidth: 130 }} options={items} />
      </Form.Item>
      <Form.Item name="amount" rules={[{ required: true }]}>
        <InputNumber min={0.01} max={10000} precision={2} prefix="¥" />
      </Form.Item>
      <Button type="primary" loading={busy} htmlType="submit">
        {label}
      </Button>
    </Form>
  );
}

export function Life({ data, run, busy, refresh, initial }) {
  const { names, actor, contacts, life } = data;
  const { modal } = App.useApp();
  const [tab, select] = useState(initial || '日常缴费');
  const [filter, choose] = useState('');
  const people = contacts.map((value) => ({ value, label: names[value] }));
  const toggle = (category, item) => run('life', { action: '偏好', category, item });
  const send = (action, args, description) => {
    const id = action === '核实' ? args.parent : newId();
    modal.confirm({
      title: '确认' + action + '？',
      content: description,
      okText: '确认办理',
      onOk: () =>
        run('life', { id, action, ...args }, () => {
          choose('');
          select('orders');
        }),
    });
  };
  const has = (category, item) => life.preferences.some((p) => p.category === category && p.item === item);
  const track = (
    <Button
      size="small"
      onClick={() => {
        choose('');
        select('orders');
        refresh();
      }}
    >
      订单与进度
    </Button>
  );
  const code = (item, title) => (
    <Space direction="vertical" align="center">
      <QRCode value={'emuvista://demo/' + actor + '/' + item} size={104} />
      <small>{title} · 仿真码</small>
    </Space>
  );
  const groups = Object.entries(life.catalog).map(([key, services]) => ({
    key,
    label: key,
    children: (
      <>
        {key === '市民服务' && (
          <Card size="small" title={'云城市民电子证照 · ' + names[actor]}>
            <Space wrap>
              {code('civic', '市民证')}
              {code('health', '医保码')}
            </Space>
            <p>挂号后请在订单中缴费或退号。仿真门诊费用 ¥15.00。</p>
          </Card>
        )}
        {key === '交通出行' && (
          <Space wrap>
            {has('乘车码', '云城公交') && code('bus', '云城公交乘车码')}
            <Button onClick={() => toggle('乘车码', '云城公交')}>
              {has('乘车码', '云城公交') ? '停用' : '开通'}乘车码
            </Button>
          </Space>
        )}
        {key === '芝麻信用' && (
          <p>先在账户服务中申请芝麻信用授权。免押租借后在订单中办理归还，查看履约记录。</p>
        )}
        {services.map(([action, item, price]) => {
          const paid = ['水费', '电费', '燃气费'].includes(action) && life.bills.includes(action);
          return (
            <Flex key={item} gap={8} wrap align="center" justify="space-between" style={{ marginBlock: 16 }}>
              <div>
                <b>{item}</b>
                {price > 0 && <small>¥{money(price)}</small>}
              </div>
              <Button
                disabled={paid}
                loading={busy}
                onClick={() => send(action, { item }, item + (price ? ' · ¥' + money(price) : ''))}
              >
                {paid ? '本月已缴' : action}
              </Button>
            </Flex>
          );
        })}
        {track}
      </>
    ),
  }));
  const tabs = [
    ...groups,
    {
      key: '共同收支',
      label: '共同收支',
      children: (
        <>
          <h3>好友往来</h3>
          {['发红包', 'AA收款'].map((label) => (
            <Amount key={label} {...{ label, send, busy }} items={people} />
          ))}
          <h3>小荷包成员</h3>
          {people.map((p) => (
            <Button key={p.value} onClick={() => toggle('小荷包', p.value)}>
              {life.members.includes(p.value) ? '移除' : '添加'}
              {p.label}
            </Button>
          ))}
          {life.shared.map((pocket) => (
            <Card
              key={pocket.owner}
              style={{ marginBlock: 12 }}
              title={names[pocket.owner] + '的小荷包 · ¥' + money(pocket.balance)}
            >
              {['存入小荷包', '小荷包支出'].map((label) => (
                <Amount
                  key={label}
                  {...{ send, busy, label }}
                  items={[{ value: pocket.owner, label: label === '存入小荷包' ? '钱包余额' : '湖畔茶铺' }]}
                />
              ))}
              {pocket.entries.map((e) => (
                <small key={e.id}>
                  {when(e.created)} · {names[e.actor]} · {e.action} ¥{money(e.amount)} {e.state}
                </small>
              ))}
            </Card>
          ))}
          {track}
        </>
      ),
    },
    {
      key: '财富',
      label: '财富与理财',
      children: (
        <>
          <p>
            仿真产品按持有整日结算，余额宝每日万分之一，稳健组合每日万分之二。转入请选申购，转出请选赎回。
          </p>
          <Amount label="申购" items={life.products.map((value) => ({ value }))} {...{ send, busy }} />
          <h3>我的持仓</h3>
          {life.orders
            .filter((r) => r.state === '持有中')
            .map((row) => (
              <Order key={row.id} {...{ row, actor, names, life, send, busy }} />
            ))}
        </>
      ),
    },
    {
      key: '公益',
      label: '公益与低碳',
      children: (
        <>
          <h3>蚂蚁森林 · {life.energy} g</h3>
          <p>每次乘坐公交后可从出行订单领取 10 g 能量，每 10 g 可参与一次植树项目。</p>
          <Space>
            {track}
            <Button
              disabled={life.energy < 10}
              onClick={() => send('公益捐赠', { item: '沙地植树' }, '捐赠 10 g 能量')}
            >
              沙地植树
            </Button>
          </Space>
        </>
      ),
    },
    {
      key: 'orders',
      label: '订单与进度',
      children: (
        <>
          <Space wrap>
            <Select
              placeholder="全部业务"
              allowClear
              style={{ width: 160 }}
              value={filter || undefined}
              onChange={(v) => choose(v || '')}
              options={[...new Set(life.orders.map((o) => o.action))].map((value) => ({ value }))}
            />
            <Button onClick={refresh}>刷新</Button>
          </Space>
          {!life.orders.length && <Empty description="暂无订单" />}
          {life.orders
            .filter((o) => !filter || o.action === filter)
            .map((row) => (
              <Order key={row.id} {...{ row, actor, names, life, send, busy }} />
            ))}
        </>
      ),
    },
  ];
  return (
    <>
      <h2>服务与订单</h2>
      <Tabs
        activeKey={tab}
        items={tabs}
        onChange={select}
        tabPosition={window.innerWidth < 640 ? 'top' : 'left'}
      />
    </>
  );
}
