import Office from './office';
import React, {useState, useEffect} from 'react';
import {Alert, Button, Form, Input, Menu, Modal, Popconfirm, Space, Statistic, Table, Tag} from 'antd';
import {AuditOutlined, CheckSquareOutlined, CodeOutlined, CustomerServiceOutlined, DashboardOutlined,
  FundProjectionScreenOutlined, ReloadOutlined, SafetyOutlined, ShopOutlined, TransactionOutlined} from '@ant-design/icons';
import {StaffActions, Brand, Status, kinds, money, mount, party, useService, when} from './shared';

const sections = [
  ['home','运营概览',DashboardOutlined], ['stores','商户与授权',ShopOutlined],
  ['apps','小程序审核',CodeOutlined], ['payments','支付与退款',TransactionOutlined],
  ['risk','交易风控',SafetyOutlined], ['settlement','清算对账',FundProjectionScreenOutlined],
  ['support','客户服务',CustomerServiceOutlined], ['audit','操作审计',AuditOutlined]
];
const col=(title,dataIndex,render)=>({title,dataIndex,render});
const time=col('时间','created',when);
const status=col('状态','status',v=><Status value={v}/>);
const number=col('流水号','id',v=><span className="mono" title={v}>{v}</span>);
const amount=col('金额（元）','amount',money);
function Desk() {
  const {data,run,notice,busy,refresh,loading}=useService();
  const [section,select]=useState(location.hash.slice(1)||'home');
  const [modal,open]=useState(null);
  const [filter,search]=useState('');
  useEffect(()=>{
    function change() {select(location.hash.slice(1)||'home');search('');refresh()}
    window.addEventListener('hashchange',change);
    return ()=>window.removeEventListener('hashchange',change);
  },[]);
  if (!data) return loading;
  const {roles,names,payments,stores,cases,events,batches,blocked}=data;
  const can=key=>roles.includes(key);
  const close=()=>open(null);
  const pending=payments.filter(p=>p.status==='requested');
  const reviews=payments.filter(p=>p.status==='review');
  const unposted=payments.filter(p=>p.status==='paid'&&!p.batch);
  const todos=[
    ['商户入驻',stores.filter(s=>s.status==='review').length,'stores','merchant'],
    ['应用上架',stores.filter(s=>s.app_status==='review').length,'apps','application'],
    ['退款申请',pending.length,'payments','refund'],
    ['大额交易',reviews.length,'risk','risk'],
    ['待对账流水',unposted.length,'settlement','reconcile'],
    ['客户咨询',cases.filter(c=>!c.reply).length,'support','support']
  ].filter(([, , ,role])=>can(role));
  const audit=[time,col('操作人','actor',v=>names[v]||v),col('操作','action'),col('业务编号','reference'),
    col('协作通知','channel',(v,r)=>v?(v+(r.message?' · 已送达':' · 待发送')):'—')];
  function table(rows,columns) {
    const selected=filter?rows.filter(r=>Object.values(r).some(v=>String(v).toLowerCase().includes(filter.toLowerCase()))):rows;
    return <Table size="middle" rowKey="id" pagination={{pageSize:8,hideOnSinglePage:true}} scroll={{x:'max-content'}} columns={columns} dataSource={selected}/>;
  }
  function button(label,action,body,confirm=false) {
    const go=()=>run(action,body);
    return confirm?<Popconfirm title={'确认'+label+'？'} onConfirm={go}><Button loading={busy}>{label}</Button></Popconfirm>:
      <Button type="primary" loading={busy} onClick={go}>{label}</Button>;
  }
  function review(store,isApp) {
    const key=isApp?'application':'merchant';
    const current=isApp?store.app_status:store.status;
    if (!can(key)) return '只读';
    const choice=current==='review'?'return':current==='published'?'offline':null;
    if (!choice) return '—';
    const title=choice==='return'?'退回补充':'下架';
    return <Space>
      {current==='review' && button('审核通过',key,{store:store.id,result:'approve'},true)}
      <Button onClick={()=>open({title,key,body:{store:store.id,result:choice},field:'note'})}>{title}</Button>
    </Space>;
  }
  function decide(p) {
    const key=p.kind==='refund'?'refund':'risk';
    if (!can(key)) return '—';
    if (p.status==='pending') return button('核实并重试',key,{id:p.id,approve:true},true);
    if (p.status!==(key==='refund'?'requested':'review')) return '—';
    return <Space>{button(key==='refund'?'同意退款':'复核放行',key,{id:p.id,approve:true},true)}
      {button('拒绝',key,{id:p.id,approve:false},true)}</Space>;
  }
  const paycols=[time,col('收支双方','payer',(v,r)=>party(names,v)+' → '+party(names,r.payee)),col('类型','kind',v=>kinds[v]),
    amount,status,col('事由','description'),col('处理','id',(_,r)=>decide(r)),number,col('原交易','original')];
  function page() {
    switch(section) {
      case 'home': return <>
        <h2>我的待办</h2>
        <div className="metrics">{todos.map(([label,n,link])=>
          <a key={link} href={'#'+link}><Statistic title={label} value={n}/><span>去处理 →</span></a>)}</div>
        <h2>最新业务动态</h2>{table(events.slice(0,8),audit)}
      </>;
      case 'stores': return table(stores,[col('门店','name'),col('类目','category'),status,col('合同号','contract'),
        col('签约服务商','provider'),col('授权范围','scope'),col('ERP 客户','customer'),col('审核意见','note'),
        col('操作','id',(_,s)=>review(s,false))]);
      case 'apps': return <>
        <p>核对签约信息与应用用途。通过后小程序将出现在个人钱包中。<a href="https://developers.alipay.com:9443/publisher">API 发布管理 ↗</a></p>
        {table(stores,[col('商家','name'),col('小程序','app'),col('应用状态','app_status',v=><Status value={v}/>),
          col('审核意见','note'),col('操作','id',(_,s)=>review(s,true))])}
      </>;
      case 'payments': return table(payments,paycols);
      case 'risk': return <>
        <h2>金额达到 500 元的待核查交易</h2>{table(reviews,paycols)}
        {can('risk') && <><h2>账户管理</h2>{table(Object.entries(names).map(([id,name])=>({id,name,
          reason:blocked.find(b=>b.id===id)?.reason})),[col('钱包','id'),col('户名','name'),
          col('状态','reason',v=>v?<Tag color="red">已暂停</Tag>:'可用'),col('原因','reason'),
          col('操作','id',(id,row)=>row.reason?button('恢复账户','unfreeze',{account:id},true):
            <Button onClick={()=>open({title:'暂停账户',key:'freeze',body:{account:id},field:'reason'})}>暂停账户</Button>)])}</>}
      </>;
      case 'settlement': return can('reconcile') ? <>
        <p>逐笔核对账本回执。批次净额为商户消费减退款，个人转账只核对流水。</p>
        <Button type="primary" loading={busy} disabled={!unposted.length} onClick={()=>run('reconcile')}>核对 {unposted.length} 笔交易</Button>
        <h2>对账批次</h2>{table(batches,[col('批次','id'),time,col('经办人','operator'),col('核对笔数','checked'),
          col('差异','differences'),col('收款','sales',money),col('退款','refunds',money),col('净额','id',(_,r)=>money(r.sales-r.refunds))])}
        <h2>交易明细</h2>{table(payments.filter(p=>p.status==='paid'),[col('批次','batch'),col('账本回执','receipt'),amount,number,time])}
      </> : null;
      case 'support': return can('support') ? <>
        <p>咨询自动生成 GLPI 工单，回复将同步到客户钱包。<a href="http://helpdesk.alipay.com/">工单台 ↗</a></p>
        {table(cases,[col('工单','id'),time,col('客户','owner',v=>names[v]),col('问题','message'),
          col('处理结果','reply'),col('经办人','handler'),col('处理','id',(ticket,c)=>c.reply?'已解决':
            <Button onClick={()=>open({title:'回复并解决',key:'support',body:{ticket},field:'reply'})}>回复</Button>),
          col('关联交易','payment')])}
      </>:null;
      case 'audit': return table(events,audit);
      default: return null;
    }
  }
  return <main className="desk">
    <header><Brand desk/><Space><a href="/office">员工工作台</a><a href="http://portal.alipay.com/">员工门户</a>
      <Tag>{data.actor.toUpperCase()}</Tag><Button icon={<ReloadOutlined/>} onClick={refresh}>刷新</Button><StaffActions actor={data.actor}/></Space></header>
    <div className="workspace">
      <Menu selectedKeys={[section]} mode="inline" onClick={({key})=>location.hash=key}
        items={sections.map(([key,label,Icon])=>({key,label,icon:<Icon/>}))}/>
      <div className="content">{notice}
        <div className="sectionHeading"><h1>{sections.find(s=>s[0]===section)?.[1]}</h1>
          <Input.Search allowClear placeholder="搜索编号、状态或姓名" value={filter} onChange={e=>search(e.target.value)}/></div>
        {page() || <Alert type="info" message="此功能需要对应岗位权限"/>}
        <footer>业务仿真 · 北京时间 · 金额以模拟人民币计</footer>
      </div>
    </div>
    <Modal title={modal?.title} open={!!modal} onCancel={close} footer={null} destroyOnHidden>
      {modal && <Form onFinish={values=>run(modal.key,{...modal.body,...values},close)}>
        <Form.Item name={modal.field} rules={[{required:true,whitespace:true}]}><Input.TextArea rows={4} maxLength={modal.field==='reply'?300:100} placeholder="填写处理说明"/></Form.Item>
        <Button type="primary" loading={busy} htmlType="submit">确认提交</Button>
      </Form>}
    </Modal>
  </main>
}
mount(location.pathname === '/office' ? Office : Desk);
