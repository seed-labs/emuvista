import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Alert, Button, Card, ConfigProvider, Empty, Flex, Select, Spin, Tag } from 'antd';
import { Dialogue } from './dialogue';
import zhCN from 'antd/locale/zh_CN';

const page = location.pathname.split('/')[1];
const route = ['jobs', 'models', 'help'].includes(page) ? page : 'articles';

function Careers({ data, run, busy }) {
  const [profile, choose] = useState(Object.keys(data.profiles)[0]);
  const applied = new Set(data.applications.map((a) => a.opening));
  return (
    <>
      <h2>我的投递</h2>
      {!data.applications.length && <p>暂未投递。每个岗位可投递一次。</p>}
      <Flex vertical gap="small">
        {data.applications.map((row) => (
          <Card key={row.opening} title={row.title} extra={<Tag color="blue">{row.status}</Tag>}>
            {row.profile} · 投递编号 {row.applicant}
            {row.notices.map((message, i) => (
              <p key={i}>{message}</p>
            ))}
          </Card>
        ))}
      </Flex>
      <h2>开放岗位</h2>
      {!data.openings.length ? (
        <Empty description="暂无开放岗位" />
      ) : (
        <>
          <Flex wrap gap="middle" align="center">
            <Select
              aria-label="候选人简历"
              value={profile}
              onChange={choose}
              style={{ minWidth: 150 }}
              options={Object.keys(data.profiles).map((value) => ({ value, label: value + '的简历' }))}
            />
            {data.profiles[profile]}
          </Flex>
          <div className="grid" style={{ marginTop: 20 }}>
            {data.openings.map((row) => (
              <article key={row.name}>
                <h3>{row.job_title}</h3>
                <p>
                  {row.name} · {row.designation}
                </p>
                <Button
                  loading={busy}
                  type="primary"
                  disabled={applied.has(row.name)}
                  onClick={() => run({ opening: row.name, profile })}
                >
                  {applied.has(row.name) ? '已投递' : '投递简历'}
                </Button>
              </article>
            ))}
          </div>
        </>
      )}
    </>
  );
}

function Articles({ data }) {
  return data.articles
    .filter((a) => a.section === (page === 'help' ? '帮助文章' : '公告'))
    .map((a, i) => (
      <details key={i}>
        <summary>{a.title}</summary>
        <p style={{ whiteSpace: 'pre-line' }}>{a.text}</p>
      </details>
    ));
}

function Chat({ data, busy, run }) {
  const question = data.history[0]?.prompt;
  function handoff() {
    if (question) sessionStorage.setItem('h98-help-draft', question);
    else sessionStorage.removeItem('h98-help-draft');
  }
  return (
    <>
      {page === 'help' && <Articles data={data} />}
      <Dialogue
        title={page === 'help' ? '智能客服' : '模型试用'}
        data={data}
        busy={busy}
        ask={(prompt) => run({ prompt })}
      />
      {page === 'help' && (
        <p>
          <a href="/help/console/" onClick={handoff}>
            {question ? '带上最近的问题，登录后确认转人工' : '登录后转人工、投诉或办理挂失'} →
          </a>
        </p>
      )}
    </>
  );
}

function Visitor() {
  const [data, setData] = useState();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run(body) {
    setError('');
    setBusy(true);
    try {
      const res = await fetch(
        '/visitor/' + route,
        body
          ? {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', 'X-Portal-Action': '1' },
              body: JSON.stringify(body),
            }
          : { cache: 'no-store' },
      );
      const value = await res.json();
      if (!res.ok) throw new Error(value.error);
      setData((previous) => ({ ...previous, ...value }));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    run();
  }, []);
  const Section = { jobs: Careers, articles: Articles, help: Chat, models: Chat }[route];
  if (!Section) return null;
  return (
    <ConfigProvider locale={zhCN}>
      {error && <Alert type="warning" message={error} showIcon />}
      {busy && !data && <Spin />}
      {data && <Section data={data} run={run} busy={busy} />}
      {(error || route !== 'articles') && (
        <Button style={{ marginTop: 18 }} onClick={() => run()} loading={busy}>
          刷新进度
        </Button>
      )}
    </ConfigProvider>
  );
}
createRoot(document.getElementById('visitor')).render(<Visitor />);
