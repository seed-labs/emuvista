import React, { useState } from 'react';
import { Button, Card, Flex, Input, Space, Tag } from 'antd';

export function Dialogue({ data, busy, ask, title }) {
  const [prompt, change] = useState('');
  return (
    <>
      <h2>
        {title}　<Tag color="blue">Qwen2.5 0.5B · 本地推理</Tag>
      </h2>
      <p>可咨询业务流程，请勿输入个人信息。付款和账户变更需在相应业务页面办理。</p>
      <Space wrap>
        {data.examples.map((example) => (
          <Button key={example} onClick={() => change(example)}>
            {example}
          </Button>
        ))}
      </Space>
      <Input.TextArea
        style={{ marginBlock: 14 }}
        rows={3}
        maxLength={250}
        value={prompt}
        onChange={(e) => change(e.target.value)}
        placeholder="选择示例或输入问题"
      />
      <Button type="primary" loading={busy} disabled={!prompt.trim()} onClick={() => ask(prompt)}>
        发送
      </Button>
      <h3 style={{ marginTop: 20 }}>最近调用</h3>
      <Flex vertical gap={12}>
        {data.history.map((h) => (
          <Card key={h.id} size="small">
            <b>{h.prompt}</b>
            <p style={{ whiteSpace: 'pre-line' }}>{h.answer}</p>
            <small>
              #{h.id} · {h.tokens} tokens · {h.created} UTC
            </small>
          </Card>
        ))}
      </Flex>
    </>
  );
}
