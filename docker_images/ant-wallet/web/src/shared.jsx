import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { App, Alert, Button, ConfigProvider, Space, Spin, Tag } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { WalletFilled } from '@ant-design/icons';
import './theme.css';

export const money = n => (n / 100).toLocaleString('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
export const when = t => new Date(t.replace(' ', 'T') + 'Z').toLocaleString('zh-CN', {hour12:false, timeZone:'Asia/Shanghai'});
export const kinds = {sale:'商户消费', bank:'银行业务',service:'生活服务',fee:'商户服务费', deposit:'充值', withdraw:'提现', split:'商户分账', transfer:'转账', refund:'退款'};
// The clearing account can appear on a receipt but is never a selectable wallet.
export const party = (names, key) => key === 'clearing' ? '内部清算户' : names[key] || key;
export const reason = {
  paid:'已完成', failed:'失败', declined:'已拒绝', pending:'待确认', requested:'待退款审批',
  review:'待复核', draft:'未提交', signed:'已签约', approved:'待签约', returned:'已退回',
  published:'已上线', offline:'已下架'
};
export function Status({value}) {
  const color = ['paid','published','signed'].includes(value) ? 'green' :
    ['failed','declined','returned'].includes(value) ? 'red' : 'blue';
  return <Tag color={color}>{reason[value] || value}</Tag>;
}
export const site = document.documentElement.dataset.site;
export const title = {personal:'蓝湾钱包', store:'商家工作台', provider:'服务商工作台', developer:'开发者工作台',support:'服务大厅'}[site];
export function Brand({desk}) {
  return <div className="brand"><WalletFilled/> {desk ? '业务运营中心' : title}<small>蚂蚁业务仿真</small></div>;
}
export function StaffActions({actor}) {
  const query = location.pathname === '/office' ? '?office=1' : '';
  useEffect(() => {
    async function verify() {
      if (document.hidden || !actor) return;
      try {
        const result = await fetch('/staff/me', {cache:'no-store'});
        if (result.status === 401 || (result.ok && (await result.text()).toLowerCase() !== actor))
          location.reload();
      } catch { /* A transient connection loss should not discard an open form. */ }
    }
    document.addEventListener('visibilitychange', verify);
    window.addEventListener('pageshow', verify);
    return () => {
      document.removeEventListener('visibilitychange', verify);
      window.removeEventListener('pageshow', verify);
    };
  }, [actor]);
  return <Space size="small">
    <form method="post" action={'/staff/switch'+query}><Button htmlType="submit">切换账号</Button></form>
    <form method="post" action={'/staff/logout'+query}><Button htmlType="submit" type="link">退出本系统</Button></form>
  </Space>;
}
export function newId() {
  // getRandomValues also works on the simulation's HTTP origins.
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 15) | 64;
  b[8] = (b[8] & 63) | 128;
  const hex = [...b].map(v => v.toString(16).padStart(2, '0')).join('');
  return hex.replace(/^(........)(....)(....)(....)/, '$1-$2-$3-$4-');
}
export async function request(path, payload) {
  const response = await fetch('./' + path, payload ? {
    method:'POST', headers:{'Content-Type':'application/json','X-H98-Action':'1'},body:JSON.stringify(payload)
  } : {});
  if (response.status === 401 && ['/office','/'].includes(location.pathname) && !site) {
    location.reload();
    throw new Error('登录已过期');
  }
  if (response.redirected) throw new Error('登录已过期，请刷新页面');
  const result = await response.json();
  if (!response.ok) throw Object.assign(new Error(result.error), {code:response.status});
  return result;
}
export function useService(guest=false, endpoint='state') {
  const [data,setData] = useState(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const {message} = App.useApp();
  async function refresh() {
    try {
      setData(await request(endpoint));
      setError('');
    } catch (e) {
      if (guest && e.code === 401) { setData(false); setError(''); }
      else setError(e.message);
    }
  }
  useEffect(() => {refresh()}, []);
  async function run(action, body={}, done) {
    setBusy(true);
    try {
      const result = await request(['session','logout'].includes(action) ? action : 'actions/' + action, body);
      done?.(result);
      if (action !== 'session') message.success(result.status ? reason[result.status] : '操作成功');
    } catch (e) { message.error(e.message); }
    finally { await refresh(); setBusy(false); }
  }
  const notice = error ? <Alert type="error" showIcon message={error} action={<Button onClick={refresh}>重试</Button>}/> : null;
  const loading = notice ? <div className="loading">{notice}{!site && <StaffActions/>}</div>
    : <div className="loading"><Spin size="large"/></div>;
  return {data,run,refresh,busy,notice,loading};
}
export function mount(Page) {
  createRoot(document.getElementById('root')).render(<ConfigProvider locale={zhCN}
    theme={{token:{colorPrimary:'#1677ff',borderRadius:10,fontFamily:'inherit'}}}>
    <App><Page/></App>
  </ConfigProvider>);
}
