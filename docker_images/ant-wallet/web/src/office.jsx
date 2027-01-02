import React, {useEffect, useState} from 'react';
import {Alert, Button, Descriptions, Empty, Form, Input, InputNumber, Menu, Modal, Pagination, Select, Space, Spin, Statistic, Table, Tabs, Tag, Timeline} from 'antd';
import {ApartmentOutlined, AppstoreFilled, BankOutlined, BellOutlined, CalendarOutlined,
  CodeOutlined, FileTextOutlined, MailOutlined, ReloadOutlined, TeamOutlined} from '@ant-design/icons';
import {StaffActions, Status, kinds, money, party, request, useService, when} from './shared';
import './office.css';

const groups = [
  ['工作台', AppstoreFilled, ['home','handover','team','mail','meetings','directory','access','asset','request']],
  ['业务运营', TeamOutlined, ['account','appeal','credit','partner','cooperation','app_release','version','sandbox','tickets']],
  ['财务中心', BankOutlined, ['cash','split','invoice','fee','shared','reports','history']],
  ['内容与服务', ApartmentOutlined, ['article','campaign','award','catalog','external','claim']],
  ['工程效能', CodeOutlined, ['release','health','duty','incident']],
];
const col = (title,dataIndex,render)=>({title,dataIndex,render,key:dataIndex});
const createTime=col('创建时间','created',when);
const tag=val=><Tag color={/失败|异常|驳回/.test(val)?'red':/办结|在线|完成|接受|生效|已发布/.test(val)?'green':'blue'}>{val}</Tag>;
const employeeOptions=(data,keys)=>Object.fromEntries(keys.map(k=>[k,data.directory[k].name+' · '+data.directory[k].department]));
const text=(title,key,type='text')=>({title,key,type});
const link=(label,key,Icon,count)=><a href={'#'+key} key={key}><Statistic title={label} value={count}/><Icon/></a>;
const standardLabels={home:'我的待办',mail:'内部邮箱',meetings:'会议日历',directory:'员工通讯录'};
const localDate=value=>value.replace('T',' ');

function InputField({title,name,type,options}) {
  let widget;
  if(type==='memo') widget=<Input.TextArea rows={4} maxLength={500}/>;
  else if(type==='money'||type==='integer') widget=<InputNumber min={type==='money'?0.01:1} precision={type==='money'?2:0} max={type==='money'?10000:1000000} addonAfter={type==='money'?'元':''}/>;
  else if (type==='text'||type==='datetime') widget=<Input type={type==='datetime'?'datetime-local':'text'} maxLength={100}/>;
  else {
    const choices=Array.isArray(type)?Object.fromEntries(type.map(t=>[t,t])):options[type]||type;
    widget=<Select showSearch optionFilterProp="label" placeholder="请选择" notFoundContent="暂无可用记录"
      options={Object.entries(choices).map(([value,label])=>({value,label}))}/>;
  }
  return <Form.Item name={name} label={title} rules={[{required:true,message:'请填写'+title}]}>{widget}</Form.Item>;
}

function Reports({data,table}) {
  const [day,date]=useState(''), [area,choose]=useState('transactions'), [shop,store]=useState('');
  const raw=data.reports[area];
  const rows=raw.filter(r=>(!day||day===r.day)&&(!shop||r.merchant===shop));
  const paid=rows.filter(r=>r.status==='paid');
  const total=kind=>paid.filter(r=>r.kind===kind).reduce((sum,r)=>sum+r.amount,0);
  const tx=area==='transactions';
  const stats=tx?{'交易笔数':rows.length,'消费金额（元）':money(total('sale')),'退款金额（元）':money(total('refund')),'消费净额（元）':money(total('sale')-total('refund'))}
    :area==='cases'?{'工单数':rows.length,'已结案':rows.filter(r=>r.status==='已结案').length}
    :{'发放份数':rows.reduce((n,r)=>n+JSON.parse(r.details).份数,0),'已核销份数':rows.filter(r=>r.status==='已使用').reduce((n,r)=>n+JSON.parse(r.details).份数,0)};
  return <>
    <Tabs activeKey={area} onChange={v=>{choose(v);store('')}} items={Object.entries({transactions:'交易与门店',cases:'客服',marketing:'营销权益'}).map(([key,label])=>({key,label}))}/>
    <Space wrap><Input type="date" allowClear value={day} onChange={e=>date(e.target.value)}/>
      {tx&&<Select allowClear style={{width:185}} placeholder="全部门店" value={shop||undefined} onChange={v=>store(v||'')}
        options={[...new Set(raw.map(r=>r.merchant).filter(Boolean))].map(value=>({value,label:value}))}/>}</Space>
    <div className="reportTotals">{Object.entries(stats).map(([title,value])=><Statistic key={title} title={title} value={value}/>)}</div>
    {table(rows,tx?[col('日期','day'),col('业务','kind',k=>kinds[k]),col('商户','merchant'),col('金额','amount',money),col('状态','status',v=><Status value={v}/>),
      col('交易编号','id'),col('核对批次','batch'),col('回单','receipt',(v,r)=>v&&<Button type="link" onClick={()=>Modal.info({title:'电子回单',width:500,
        content:<Descriptions column={1} items={Object.entries({'流水':r.id,'时间':when(r.created),'借方':party(data.options.wallet||{},r.payer),'贷方':party(data.options.wallet||{},r.payee),'金额':money(r.amount),'账本结果':r.receipt})
        .map(([label,children])=>({key:label,label,children}))}/>})}>查看</Button>)]
      :area==='cases'?[col('日期','day'),col('工单','id'),col('类型','category'),col('关联交易','payment'),col('处理人','agent'),col('状态','status',tag)]
      :[col('日期','day'),col('单号','id'),col('权益','title'),col('活动记录','details',d=>{const v=JSON.parse(d);return '#'+v.活动+' · '+v.客户+' · '+v.份数+' 份'}),col('状态','status',tag)])}
  </>;
}

function TeamActivity({data, table, search}) {
  const [activity, setActivity] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    let timer;
    async function refreshTeam() {
      try {
        const result = await request('team-activity');
        if (!active) return;
        setActivity(result);
        setError('');
      } catch (e) {
        if (!active) return;
        setError(e.message);
        if (e.code === 403) return;
      }
      timer = setTimeout(refreshTeam, 15000);
    }
    refreshTeam();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [data]);
  if (error) return <Alert showIcon type="error" message={error}/>;
  if (!activity) return <div className="loading"><Spin/></div>;

  const members = new Map(activity.members.map(person => [person.id, {...person}]));
  const roots = [];
  for (const member of members.values()) {
    const manager = members.get(member.manager);
    member.managerName = manager?.name;
    if (manager && !search.trim()) {
      if (!manager.children) manager.children = [];
      manager.children.push(member);
    } else {
      roots.push(member);
    }
  }
  const recent = activity.recent.map(row => ({...row, name: members.get(row.actor)?.name || row.actor}));
  return <>
    <div className="actions"><span>最近办理 · 每 15 秒自动刷新</span></div>
    {table(recent, [
      col('时间', 'created', when), col('经办人', 'name'), col('操作', 'action', tag),
      col('业务摘要', 'summary'), col('关联编号', 'reference', value => value ?? '—'),
    ], {pagination: {pageSize: 5, showSizeChanger: false, hideOnSinglePage: true}})}
    <h2>团队成员（{members.size}）</h2>
    {table(roots, [
      col('姓名', 'name', (name, member) => <><b>{name}</b> {!member.active && <Tag>已停用</Tag>}</>),
      col('工号', 'id', value => value.toUpperCase()), col('部门', 'department'), col('岗位', 'title'),
      col('直属上级', 'managerName', value => value || '—'), col('最近操作', 'lastAction', value => value || '—'),
      col('办理时间', 'lastAt', value => value ? when(value) : '—'),
    ], {pagination: false, expandable: {defaultExpandAllRows: true}})}
  </>;
}

function Handover({data}) {
  const [input, setInput] = useState(() => (new URLSearchParams(location.search).get('ref') || '').slice(0,100));
  const [query, setQuery] = useState(input);
  const [page, setPage] = useState(1);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true, timer;
    setResult(null);
    setError('');
    async function refresh() {
      try {
        const rows = await request('handover?' + new URLSearchParams({q: query, page}));
        if (!active) return;
        setResult(rows);
        setError('');
      } catch (e) {
        if (!active) return;
        setError(e.message || '交接记录暂时不可用');
        if (e.code === 403) return;
      }
      timer = setTimeout(refresh, 15000);
    }
    refresh();
    return () => { active = false; clearTimeout(timer); };
  }, [data, query, page]);

  function search(value) {
    const term = String(value).trim();
    setInput(term);
    setQuery(term);
    setPage(1);
  }
  const kinds = {order: '订单', case: '工单', task: '事项'};
  const reference = (label, value) => <Button type="link" size="small"
    onClick={() => search(value)}>{label} {value}</Button>;
  return <>
    <div className="actions handoverSearch">
      <Input.Search allowClear value={input} maxLength={100} aria-label="查找交接记录"
        placeholder="输入业务编号或关联编号" onChange={e => setInput(e.target.value)} onSearch={search}/>
      <span>点击编号查看处理沿革 · 每 15 秒自动刷新</span>
    </div>
    {error ? <Alert type="error" showIcon message={error}/> :
      !result ? <div className="loading"><Spin/></div> :
      !result.items.length ? <Empty description={query ? '未找到相关交接记录' : '暂无交接记录'}/> :
      <div className="handover">
        <Timeline items={result.items.map(row => ({key: row.id, children: <>
          <Space wrap>
            <strong>{row.title}</strong>{tag(row.status)}
            <span>{row.actor}</span><time>{when(row.created)}</time>
          </Space>
          <p>{row.summary}</p>
          <Space wrap size={[8, 0]}>
            {reference(kinds[row.kind], row.reference)}
            {row.links.map(link => <React.Fragment key={link.label + link.value}>
              {reference(link.label, link.value)}
            </React.Fragment>)}
          </Space>
          <div className="advice">
            <Tag color="geekblue">模型辅助复核</Tag>
            {row.phase === 'ready' && row.advice ? row.advice :
              row.phase === 'pending' ? '正在生成复核建议…' : '复核建议暂时不可用，稍后自动重试'}
          </div>
        </>}))}/>
        <Pagination current={page} pageSize={20} total={result.total} showSizeChanger={false}
          showTotal={n => '共 ' + n + ' 条记录'} onChange={setPage}/>
      </div>}
  </>;
}

function HistoricalOrders() {
  const [query, search] = useState('');
  const [page, setPage] = useState(1);
  const [result, setResult] = useState({orders: [], total: 0});
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    request('history-orders?' + new URLSearchParams({q: query, page}))
      .then(rows => { if (active) setResult(rows); })
      .catch(e => { if (active) setError(e.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [query, page]);
  return <>
    <Input.Search allowClear placeholder="订单、工单、知识（KB）、聊天（IM）、商户或顾客编号，或商户名称"
      onSearch={value => { search(value.trim()); setPage(1); }}/>
    {error ? <Alert showIcon type="error" message={error}/> :
      <Table rowKey="id" loading={loading} dataSource={result.orders} scroll={{x:'max-content'}}
        columns={[col('订单号','id'),col('下单时间（北京时间）','at',v=>v.slice(0,19).replace('T',' ')),
          col('商户','name'),col('商户编号','shop'),col('城市','city'),col('顾客编号','customer'),
          col('金额（元）','cents',money),col('关联工单','tickets'),
          col('交接','handover',(_,row) => <a href={'/office?ref='+encodeURIComponent(row.id)+'#handover'}>查看交接</a>)]}
        pagination={{current:page,pageSize:25,total:result.total,showSizeChanger:false,
          showTotal:n=>'共 '+n+' 笔',onChange:setPage}}/>}
  </>;
}

export default function Office(){
  const {data,notice,refresh,loading,busy,run}=useService(false,'office-state');
  const [section,select]=useState(location.hash.slice(1)||(new URLSearchParams(location.search).has('ref')?'handover':'home'));
  const [search,filter]=useState(''), [modal,open]=useState(null), [folder,switchFolder]=useState('in');
  useEffect(()=>{
    document.title='员工工作台';
    const change=()=>{select(location.hash.slice(1)||'home');filter('');open(null);refresh()};
    window.addEventListener('hashchange',change);
    return ()=>window.removeEventListener('hashchange',change);
  },[]);
  if(!data) return loading;
  const {actor,directory,roles,forms,options,tasks,mail,meetings}=data;
  const labels={...standardLabels};
  if(data.handoverEnabled) labels.handover='业务交接';
  if(data.teamEnabled) labels.team='团队动态';
  if(data.reports) { labels.reports='经营报表'; labels.history='历史订单查询'; }
  if(data.tickets) labels.tickets='客服分派';
  if(data.checks) labels.health='监控与值班';
  if(data.calls) labels.sandbox='接口沙箱';
  for(const [key,form] of Object.entries(forms)) labels[key]=form.label;
  const menu=groups.map(([label,Icon,keys])=>({key:label,label,icon:<Icon/>,children:keys.filter(k=>labels[k]).map(key=>({key,label:labels[key]}))})).filter(item=>item.children.length);
  const group=menu.find(item=>item.children.some(c=>c.key===section));
  const recipients=employeeOptions(data,Object.keys(directory));
  const name=id=>directory[id]?.name||(id==='system'?'工作台通知':id);
  const todo=tasks.filter(row=>row.steps.length&&row.assignee===actor&&/待|中$|已受理|草稿|申诉/.test(row.status));
  const unread=mail.filter(m=>m.recipient===actor&&!m.opened);
  const invites=meetings.filter(m=>m.guest===actor&&m.response==='待回复');
  const close=()=>open(null);
  const operate=(action,body,done=close)=>run('office/'+action,body,done);
  function table(rows,columns,extra={}){
    const q=search.toLowerCase().trim();
    return <Table size="middle" rowKey="id" dataSource={rows.filter(r=>!q||JSON.stringify(r).toLowerCase().includes(q))}
      scroll={{x:'max-content'}} columns={columns} pagination={{pageSize:10,hideOnSinglePage:true}} {...extra}/>;
  }
  function ask(title,action,fields,body={},initial={}){
    open({title,fields,initial,submit:v=>operate(action,{...body,...v})});
  }
  function create(){
    const form=forms[section];
    const fields=[text('事项标题','title'),text('经办人','assignee',employeeOptions(data,form.assignees)),
      ...Object.entries(form.fields).map(([key,t])=>text(key,key,t))];
    open({title:'新建 · '+form.label,fields,initial:{assignee:form.assignees.includes(actor)?actor:form.assignees[0]},
      submit:({title,assignee,...details})=>{
        for(const [key,t] of Object.entries(form.fields)) if(t==='money') details[key]=Math.round(details[key]*100);
        operate('create',{title,assignee,kind:section,details});
      }});
  }
  function detail(row){
    const items=Object.entries(row.details).map(([label,v])=>{
      const type=forms[row.kind].fields[label];
      return {key:label,label,children:type==='money'?money(v)+' 元':options[type]?.[v]||v};
    });
    return <div className="history"><Descriptions column={2} size="small" items={items}/>
      {row.payment&&<p>账本流水　{row.payment}</p>}
      <Timeline items={row.history.map(h=>({children:<><strong>{h.action}</strong>　{name(h.operator)} · {when(h.created)}<div>{h.note}</div></>}))}/></div>;
  }
  function taskTable(rows){
    return table(rows,[col('编号','id',v=>'#'+v),col('事项','title',(v,r)=><><b>{v}</b><small>{labels[r.kind]}</small></>),
      col('提交人','owner',name),col('经办人','assignee',name),col('状态','status',tag),col('更新','updated',when),
      col('办理','steps',(steps,r)=><Space>{steps.map(step=><Button size="small" key={step} disabled={busy} onClick={()=>
        ask(step+' · '+r.title,'advance',[text('办理说明或结果编号','note','memo')],{step,id:r.id,status:r.status})}>{step}</Button>)}</Space>)],
      {expandable:{expandedRowRender:detail}});
  }
  const write=recipient=>ask('写邮件','send',[text('收件人','recipient',recipients),text('主题','subject'),text('正文','body','memo')],{},{recipient});
  const invite=()=>ask('安排会议','invite',[text('参会人','guest',recipients),text('主题','subject'),text('会议室','location'),text('开始时间','starts','datetime'),text('结束时间','ends','datetime')]);
  function page(){
    if(forms[section]) return <>
      <div className="actions"><span>展开单号查看业务信息和办理记录</span>{!forms[section].intakeOnly&&<Button type="primary" onClick={create}>新建事项</Button>}</div>
      {taskTable(tasks.filter(t=>t.kind===section))}</>;
    switch(section){
      case 'home':return <>
        <div className="hello"><div><small>{directory[actor].department}　/　{actor.toUpperCase()}</small><h2>{name(actor)}，你好</h2></div>
          <Space wrap><Button onClick={()=>write()}>写邮件</Button><Button type="primary" onClick={invite}>安排会议</Button></Space></div>
        <div className="metrics">{link('待办理','home',FileTextOutlined,todo.length)}{link('未读邮件','mail',MailOutlined,unread.length)}
          {link('会议邀请','meetings',CalendarOutlined,invites.length)}{link('我的申请','mine',BellOutlined,tasks.filter(t=>t.owner===actor).length)}</div>
        <h2>待我处理</h2>{taskTable(todo)}
        <h2>最近提交</h2>{taskTable(tasks.filter(t=>t.owner===actor).slice(0,5))}</>;
      case 'mine':return taskTable(tasks.filter(t=>t.owner===actor));
      case 'handover':return <Handover data={data}/>;
      case 'team':return <TeamActivity data={data} table={table} search={search}/>;
      case 'directory':return table(Object.values(directory),[col('工号','id'),col('员工','name'),col('部门','department'),col('邮箱','email'),
        col('联系','send',(_,r)=><Button onClick={()=>write(r.id)}>写邮件</Button>)]);
      case 'mail':return <>
        <Tabs activeKey={folder} items={[{key:'in',label:'收件箱 '+unread.length},{key:'out',label:'已发送'}]}
          onChange={switchFolder} tabBarExtraContent={<Button type="primary" onClick={()=>write()}>写邮件</Button>}/>
        {table(mail.filter(r=>r[folder==='in'?'recipient':'sender']===actor),[col('主题','subject',(v,r)=>
          <Button type="link" onClick={()=>{if(!r.opened&&r.recipient===actor) operate('read',{id:r.id},()=>{});
            Modal.info({title:v,width:550,content:<><p>{name(r.sender)} → {name(r.recipient)}</p><div style={{whiteSpace:'pre-wrap'}}>{r.body}</div></>})}}>
            {folder==='in'&&!r.opened?<b>● {v}</b>:v}</Button>),col('发件人','sender',name),col('收件人','recipient',name),createTime,
            col('操作','reply',(_,r)=>directory[r.sender]&&folder==='in'&&<Button onClick={()=>write(r.sender)}>回复</Button>)])}</>;
      case 'meetings':return <>
        <div className="actions"><span>按北京时间排列</span><Button type="primary" onClick={invite}>安排会议</Button></div>
        {table(meetings,[col('会议','subject'),col('会议室','location'),col('开始','starts',localDate),col('结束','ends',localDate),
          col('发起人','organizer',name),col('受邀人','guest',name),col('状态','response',tag),
          col('操作','act',(_,r)=><Space>{(r.organizer===actor&&r.response!=='已取消'?['已取消']:r.guest===actor&&r.response==='待回复'?['已接受','已拒绝']:[])
            .map(result=><Button key={result} loading={busy} onClick={()=>operate('respond',{id:r.id,result})}>{result.slice(1)}</Button>)}</Space>)])}</>;
      case 'health':return <>
        <p>每 30 秒检查一次内部服务端口，在线服务中断时生成处置单。<a href="#incident">查看处置单</a></p>
        {table(data.checks,[col('应用','service'),col('负责人','owner',name),col('连通性','status',tag),col('最近检查','observed',when)],{rowKey:'service'})}
        <h2>值班安排</h2>{taskTable(tasks.filter(t=>t.kind==='duty'))}</>;
      case 'tickets':return <>
        <p>按工单号分派或转交，前往<a href="/#support">客服台</a>回复和结案。</p>
        {table(data.tickets,[col('单号','id'),col('客户','owner'),col('内容','message'),col('类别','category'),col('经办人','agent',name),col('备注','note'),
          col('处理','reply',(v,r)=>v||<Button onClick={()=>ask('转交 #'+r.id,'assign',[text('处理人','agent',employeeOptions(data,data.agents)),
            text('类型','category',['业务咨询','交易争议','投诉']),text('转交说明','note','memo')],{id:r.id})}>分派或转交</Button>)])}</>;
      case 'sandbox':return <>
        <p>调用当前已发布门店目录，只读接口。</p>
        <Button type="primary" loading={busy} onClick={()=>operate('sandbox',{},r=>Modal.info({title:'GET /stores',content:<pre>{JSON.stringify(r.stores,null,2)}</pre>}))}>试用接口</Button>
        <h2>沙箱调用记录</h2>{table(data.calls,[createTime,col('操作人','operator',name),col('接口','method'),col('结果','result')])}</>;
      case 'history':return <HistoricalOrders/>;
      case 'reports':return <Reports data={data} table={table}/>;
      default:return <Empty description="当前岗位未开通此功能"/>;
    }
  }
  const available=section==='mine'||labels[section];
  return <main className="desk office"><header><div className="brand"><AppstoreFilled/>员工工作台</div>
    <Space wrap><a href="http://portal.alipay.com/">员工门户</a>
      {roles.some(k=>['support','application','merchant','risk','reconcile','refund'].includes(k))&&<a href="/">业务运营中心</a>}
      <Tag>{name(actor)}</Tag><Button icon={<ReloadOutlined/>} onClick={refresh}>刷新</Button><StaffActions actor={data.actor}/></Space></header>
    <div className="workspace"><Menu selectedKeys={[section]} mode="inline" items={menu} defaultOpenKeys={[group?.key||'工作台']}
      onClick={({key})=>location.hash=key}/>
      <div className="content">{notice}<div className="sectionHeading"><h1>{section==='mine'?'我的申请':labels[section]||'岗位权限'}</h1>
        {!['history','handover'].includes(section) && <Input.Search allowClear value={search} onChange={e=>filter(e.target.value)}
          placeholder={section === 'team' ? '按姓名、工号或业务编号查找' : '按标题、工号或状态查找'}/>}</div>
        {available?page():<Alert type="info" message="此岗位尚未开通该功能，可从工作台提交权限申请。"/>}
        <footer>北京时间</footer>
      </div></div>
    <Modal title={modal?.title} open={!!modal} onCancel={close} footer={null} destroyOnHidden>
      {modal&&<Form layout="vertical" onFinish={modal.submit} initialValues={modal.initial}>
        {modal.fields.map(f=><InputField key={f.key} name={f.key} title={f.title} type={f.type} options={options}/>)}
        <Button type="primary" htmlType="submit" loading={busy}>确认提交</Button></Form>}
    </Modal></main>
}
