import React, { useEffect } from 'react';
import { Button, Form, Input, Select, Space, Tag } from 'antd';
import { money, when } from './shared';
import { Requests } from './requests';

export function HelpDesk({ data, run, busy, refresh }) {
  const [form] = Form.useForm();
  useEffect(() => {
    const draft = sessionStorage.getItem('h98-help-draft');
    if (draft) {
      form.setFieldValue('message', draft);
      sessionStorage.removeItem('h98-help-draft');
    }
  }, [form]);
  return (
    <div className="columns">
      <div>
        <section className="panel">
          <h2>转人工 · {data.name}</h2>
          <Form
            form={form}
            layout="vertical"
            initialValues={{ category: '业务咨询' }}
            onFinish={(v) =>
              run('case', { id: v.id, message: '【' + v.category + '】' + v.message }, () =>
                form.resetFields(),
              )
            }
          >
            <Form.Item name="category" label="诉求类型">
              <Select
                options={['业务咨询', '投诉', '交易争议', '应用审核申诉'].map((value) => ({ value }))}
              />
            </Form.Item>
            {data.payments.length > 0 && (
              <Form.Item name="id" label="关联交易（选填）">
                <Select
                  allowClear
                  options={data.payments.map((r) => ({
                    value: r.id,
                    label: r.description + ' · ¥' + money(r.amount) + ' · ' + r.id.slice(0, 8),
                  }))}
                />
              </Form.Item>
            )}
            <Form.Item label="情况说明" name="message" rules={[{ required: true, whitespace: true }]}>
              <Input.TextArea rows={4} maxLength={270} placeholder="请描述需要协助的事项" />
            </Form.Item>
            <Space>
              <Button type="primary" htmlType="submit" loading={busy}>
                转人工工单
              </Button>
              <a href="/help/">返回智能客服</a>
            </Space>
          </Form>
        </section>
        {data.actor !== 'provider' && (
          <section className="panel">
            <Requests {...{ data, run, busy, refresh }} support />
          </section>
        )}
      </div>
      <section className="panel">
        <h2>处理进度</h2>
        {!data.cases.length && <p>暂无工单</p>}
        {data.cases.map((row) => (
          <article key={row.id}>
            <h3>
              工单 #{row.id} <Tag color={row.reply ? 'green' : 'blue'}>{row.reply ? '已解决' : '处理中'}</Tag>
            </h3>
            <small>
              {when(row.created)}　{row.payment}
            </small>
            <p>{row.message}</p>
            <b>{row.reply}</b>
          </article>
        ))}
      </section>
    </div>
  );
}
