import React, {useEffect, useState} from 'react';
import {Alert, Button, Empty, Form, Input, InputNumber, Modal, QRCode, Segmented, Select, Space} from 'antd';
import {ArrowRightOutlined, BankOutlined, BookFilled, CoffeeOutlined, CustomerServiceOutlined,
  EyeInvisibleOutlined, EyeOutlined, FileTextOutlined, QrcodeOutlined, ReloadOutlined, ShopOutlined,
  SwapOutlined, UserOutlined, WalletOutlined} from '@ant-design/icons';
import {Brand, Status, kinds, money, mount, newId, request, useService, when} from './shared';

function Accounts({select}) {
  const [profiles,setProfiles] = useState([]);
  const [error,setError] = useState('');
  useEffect(() => { request('profiles').then(setProfiles).catch(e=>setError(e.message)); }, []);
  return <div className="accounts">
    <h2>选择体验身份</h2>
    <p>所有身份和余额仅限本次仿真。无需真实账号，资金不可提现。</p>
    {error && <Alert message={error} type="error"/>}
    {profiles.map(p=><button className="row" key={p.key} onClick={()=>select(p.key)}>
      <i>{p.type==='personal'?<UserOutlined/>:<ShopOutlined/>}</i><b>{p.name}</b>
      <span className="push">{{personal:'个人钱包',store:'商家服务',provider:'服务商'}[p.type]} <ArrowRightOutlined/></span>
    </button>)}
  </div>;
}

function Cashier({data,run,dialog,close,busy}) {
  const [id]=useState(newId);
  const {mode,item}=dialog;
  const refund=mode==='refund', transfer=mode==='transfer';
  const limit=refund ? remaining(data,item) : Math.min(data.balance,1000000);
  const submit=({amount,description,payee})=>run(refund?'refund':'pay',
    {id,amount:Math.round(amount*100),description,original:refund?item.id:undefined,payee:payee||item?.id}, close);
  return <Form layout="vertical" onFinish={submit} requiredMark={false}
    initialValues={{payee:transfer?item?.id:undefined,description:refund?'商品退回':transfer?'钱包转账':item.app}}>
    <h2>{refund?'申请退款':transfer?'转账给朋友':item.name}</h2>
    {transfer && <Form.Item name="payee" label="收款人" rules={[{required:true}]}>
      <Select placeholder="选择联系人" options={data.contacts.map(k=>({value:k,label:data.names[k]}))}/>
    </Form.Item>}
    <Form.Item name="amount" label={refund?'退款金额':'金额'} rules={[{required:true}]}>
      <InputNumber prefix="¥" min={0.01} max={limit/100} precision={2} size="large" style={{width:'100%'}} placeholder="0.00"/>
    </Form.Item>
    <Form.Item name="description" label={refund?'退款原因':'备注'} rules={[{required:true,whitespace:true}]}>
      <Input maxLength={80}/>
    </Form.Item>
    <p>{refund?'可退金额':'可用余额'} ¥{money(limit)}　{!refund && '单笔满 500 元进入人工复核'}</p>
    <Button block size="large" type="primary" loading={busy} htmlType="submit" disabled={limit<=0}>
      {refund?'提交申请':transfer?'确认转账':'确认付款'}
    </Button>
  </Form>;
}

function remaining(data,item) {
  return item.amount-data.payments.filter(x=>x.original===item.id&&!['declined','failed'].includes(x.status))
    .reduce((n,x)=>n+x.amount,0);
}

function Merchant({shop,run,busy}) {
  const [app,setApp] = useState(shop.app||shop.name+'小程序');
  const btn=(action,label,body={})=><Button type="primary" loading={busy} onClick={()=>run(action,body)}>{label}</Button>;
  return <section className="panel">
    <h2>{shop.name} <Status value={shop.status}/></h2>
    <p>{shop.category} · {shop.contract || '核对经营主体后提交入驻申请'}</p>
    {shop.note && <Alert type="warning" message={shop.note}/>}
    {['draft','returned'].includes(shop.status) && btn('apply','提交商户入驻')}
    {shop.status==='approved' && btn('sign','确认签约')}
    {shop.status==='signed' && <>
      <h3>服务商授权</h3>
      <p>{shop.provider||'西湖数字服务'} · 订单查询与对账</p>
      {shop.provider ? btn('revoke','撤销授权') : btn('grant','授权服务商')}
      <h3>我的小程序 <Status value={shop.app_status}/></h3>
      {['draft','returned','offline'].includes(shop.app_status) ?
        <Space.Compact><Input value={app} onChange={e=>setApp(e.target.value)} maxLength={32}/>
          {btn('submit','提交审核',{app})}</Space.Compact> : <p>{shop.app}</p>}
    </>}
  </section>;
}

function Provider({data,select,refresh,notice}) {
  const [store,setStore]=useState(null);
  const [switching,toggle]=useState(false);
  const [query,search]=useState('');
  const active=data.stores.find(s=>s.name===store) || data.stores[0];
  const rows=data.payments.filter(p=>p.name===active?.name && p.id.includes(query.trim()));
  const net=rows.filter(p=>p.status==='paid').reduce((v,p)=>v+(p.kind==='sale'?p.amount:-p.amount),0);
  return <main className="wallet">
    <header><Brand/><Space><Button onClick={refresh}>刷新</Button><Button onClick={()=>toggle(true)}>切换身份</Button></Space></header>
    {notice}
    <section className="panel">
      <h2>{data.name} · 受托商户</h2>
      {active ? <>
        <Select value={active.name} onChange={setStore} style={{minWidth:160}} options={data.stores.map(s=>({value:s.name}))}/>
        <p>授权范围　{active.scope}　·　仅限查阅</p>
        <Input.Search allowClear placeholder="按流水号查询" value={query} onChange={e=>search(e.target.value)}/>
        <h3>当前查询净额　¥{money(net)}</h3>
        {rows.map(p=><article key={p.id}>
          <p>{when(p.created)}　{kinds[p.kind]} ¥{money(p.amount)}　<Status value={p.status}/></p>
          <small>{p.id} · {p.batch?'对账批次 '+p.batch:'未对账'}</small>
        </article>)}
        {!rows.length && <Empty description="尚无相关订单"/>}
      </>:<Empty description="暂无商户授权"/>}
    </section>
    <Modal open={switching} onCancel={()=>toggle(false)} footer={null}><Accounts select={key=>{toggle(false);select(key)}}/></Modal>
  </main>
}

function Wallet() {
  const {data,run,busy,refresh,notice,loading}=useService(true);
  const [dialog,open]=useState(null), [tab,setTab]=useState('全部'), [hidden,hide]=useState(false);
  const close=()=>open(null);
  const select=account=>run('session',{account},()=>{close();setTab('全部')});
  if(data===null) return loading;
  if(!data) return <main className="welcome"><Brand/>{notice}<Accounts select={select}/></main>;
  if(data.kind==='provider') return <Provider {...{data,select,refresh,notice}}/>;
  const {actor,kind,names,payments,stores,shops,cases}=data;
  const personal=kind==='personal';
  const item=dialog?.item, mode=dialog?.mode;
  const transactions=payments.filter(p=>tab==='全部'||(tab==='退款'?p.kind==='refund':
    p.status==='paid' && (tab==='收入'?p.payee:p.payer)===actor));
  return <main className="wallet">
    <header><Brand/><Space><Button shape="circle" aria-label="刷新" icon={<ReloadOutlined/>} onClick={refresh}/>
      <Button onClick={()=>open({mode:'switch'})}>{names[actor]} · 切换</Button></Space></header>
    {notice}
    {data.frozen && <Alert message="账户已暂停交易，请联系客户服务。" type="warning"/>}
    <div className="columns"><div>
      <section className="balance">
        <div>钱包余额（元） <Button type="text" aria-label="显示或隐藏余额" style={{color:'white'}} onClick={()=>hide(!hidden)}
          icon={hidden?<EyeInvisibleOutlined/>:<EyeOutlined/>}/></div>
        <strong>{hidden?'••••••':money(data.balance)}</strong>
        <div className="shortcuts">
          {personal && <button onClick={()=>open({mode:'transfer'})}><SwapOutlined/>转账</button>}
          <button onClick={()=>open({mode:'receive'})}><QrcodeOutlined/>收款</button>
          <button onClick={()=>open({mode:'support'})}><CustomerServiceOutlined/>客服</button>
          <button onClick={()=>document.querySelector('#bills').scrollIntoView({behavior:'smooth'})}><FileTextOutlined/>账单</button>
        </div>
      </section>
      {personal ? <section className="panel"><h2>附近小程序</h2>
        {shops.map(s=><button key={s.id} className="row" onClick={()=>open({mode:'sale',item:s})}>
          <i className={s.id==='tea'?'warm':''}>{s.id==='tea'?<CoffeeOutlined/>:<BookFilled/>}</i>
          <div><b>{s.name}</b><small>{s.app}</small></div><span className="push">去付款 →</span>
        </button>)}
        <Button block type="dashed" onClick={()=>open({mode:'code'})}>输入收款码</Button>
      </section>:<Merchant shop={stores[0]} run={run} busy={busy}/>}
      <section className="panel"><h2>我的服务</h2>
        <button className="row" onClick={()=>open({mode:'support'})}><i><CustomerServiceOutlined/></i>客户服务
          <span className="push">{cases.length} 条记录 →</span></button>
        <a className="row" href="../alipay/"><i><BankOutlined/></i>支付宝服务目录<span className="push">查看 →</span></a>
      </section>
    </div><section id="bills" className="panel">
      <h2>交易账单</h2><Segmented block value={tab} options={['全部','收入','支出','退款']} onChange={setTab}/>
      {!transactions.length && <Empty description="尚无相关交易"/>}
      {transactions.map(p=>{
        const incoming=p.payee===actor;
        return <button className="row" key={p.id} onClick={()=>open({mode:'receipt',item:p})}>
          <i>{p.kind==='transfer'?<SwapOutlined/>:<WalletOutlined/>}</i>
          <div><b>{names[incoming?p.payer:p.payee]} · {kinds[p.kind]}</b><small>{when(p.created)}</small></div>
          <div className="push"><b className={incoming && p.status==='paid'?'positive':''}>{incoming?'+':'−'}{money(p.amount)}</b>
            <small><Status value={p.status}/></small></div>
        </button>
      })}
    </section></div>
    <footer>仅限演示 · 非官方支付服务 · 所有款项均为仿真资金</footer>
    <Modal open={!!dialog} footer={null} onCancel={close} destroyOnHidden width={440}>
      {mode==='switch' && <Accounts select={select}/>}
      {['transfer','refund','sale'].includes(mode) && <Cashier key={mode} {...{data,run,dialog,close,busy}}/>}
      {mode==='receive' && <div className="receive"><h2>{names[actor]} · 模拟收款码</h2>
        <QRCode value={'emuvista://wallet/'+actor}/><p>在其他仿真钱包中输入收款码 <b>{actor}</b></p></div>}
      {mode==='code' && <Form onFinish={({code})=>{
        const id=code.trim().replace('emuvista://wallet/','');
        const shop=shops.find(s=>s.id===id);
        if(shop) open({mode:'sale',item:shop});
        else if(data.contacts.includes(id)) open({mode:'transfer',item:{id}});
        else open({mode:'code',error:true});
      }}><h2>输入收款码</h2><Form.Item name="code" rules={[{required:true}]}><Input placeholder="仅限仿真钱包"/></Form.Item>
        {dialog.error && <p>未找到可用的收款方</p>}<Button htmlType="submit" type="primary">核对收款方</Button></Form>}
      {mode==='receipt' && <>
        <h2>{kinds[item.kind]} ¥{money(item.amount)}</h2>
        <Status value={item.status}/><p>{names[item.payer]} → {names[item.payee]}</p>
        <p>{item.description}</p><small>流水号　{item.id}</small>
        {item.original && <small>原交易　{item.original}</small>}
        <p>{item.batch?'已对账 · 批次 '+item.batch:when(item.created)}</p>
        <Space wrap>
          {personal && item.status==='paid' && item.kind==='sale' && remaining(data,item)>0 &&
            <Button onClick={()=>open({mode:'refund',item})}>申请退款</Button>}
          {personal && item.status==='pending' && item.payer===actor &&
            <Button loading={busy} onClick={()=>run('retry',{id:item.id},close)}>核实并重试</Button>}
          <Button onClick={()=>open({mode:'support',item})}>咨询此笔交易</Button>
        </Space>
      </>}
      {mode==='support' && <><h2>客户服务</h2>
        {item && <p>交易 {item.id}</p>}
        <Form onFinish={({message})=>run('case',{message,id:item?.id},close)}>
          <Form.Item name="message" rules={[{required:true,whitespace:true}]}><Input.TextArea maxLength={300} placeholder="请输入问题，不要填写真实个人资料"/></Form.Item>
          <Button loading={busy} type="primary" htmlType="submit">提交咨询</Button>
        </Form>
        {cases.map(c=><article key={c.id}><h3>工单 #{c.id}</h3>{c.message}<p>{c.reply||'等待客服处理'}</p></article>)}
      </>}
    </Modal>
  </main>
}
mount(Wallet);
