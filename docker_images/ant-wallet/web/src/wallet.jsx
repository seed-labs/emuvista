import React, {useState} from 'react';
import {Alert, Button, Empty, Flex, Form, Input, InputNumber, Modal, QRCode, Segmented, Select, Space} from 'antd';
import {BankOutlined, CustomerServiceOutlined,
  EyeInvisibleOutlined, EyeOutlined, FileTextOutlined, QrcodeOutlined, ReloadOutlined, LockOutlined,
  SwapOutlined, UserOutlined, WalletOutlined} from '@ant-design/icons';
import {PartnerPanel, Statement} from './partners';
import {HelpDesk} from './support';
import {Assistant, Inbox, MiniPrograms} from './assistant';
import {PaymentCode, Rewards} from './checkout';
import {Life} from './lifestyle';
import {Banking} from './bank';
import {Requests} from './requests';
import {Brand, Status, kinds, money, mount, newId, party, site, title, useService, when} from './shared';

document.title = title + ' · 业务仿真';

function Login({run,busy,notice}) {
  const role = {personal:'个人',store:'商家',provider:'服务商',developer:'开发者（商户或服务商）',support:'个人、商家或服务商'}[site];
  return <main className="welcome">
    <Brand/>
    <section className="accounts">
      <h1>{role}演示账号登录</h1>
      <p>仅限本地仿真。请使用本次编译生成的演示账号及 H98 密码，切勿输入真实账户信息。</p>
      {notice}
      <Form layout="vertical" autoComplete="off" requiredMark={false} onFinish={values=>run('session',values)}>
        <Form.Item label="演示账号" name="account" rules={[
          {required:true,pattern:/^[a-z]{2,12}$/,message:'请填写分配的演示账号短名'}]}>
          <Input prefix={<UserOutlined/>} size="large" maxLength={12} autoComplete="off" placeholder="演示账号短名"/>
        </Form.Item>
        <Form.Item label="仿真密码" name="password" rules={[
          {required:true,pattern:/^H98-[a-f0-9]{20}$/,message:'请使用本次编译分配的 H98 演示密码'}]}>
          <Input.Password prefix={<LockOutlined/>} size="large" maxLength={24} autoComplete="new-password" placeholder="H98-…"/>
        </Form.Item>
        <Button block type="primary" size="large" loading={busy} htmlType="submit">登录</Button>
      </Form>
    </section>
    <footer>非官方演示环境 · 所有余额均为仿真资金</footer>
  </main>;
}

function Cashier({data,run,dialog,close,busy}) {
  const [id]=useState(newId);
  const {mode,item}=dialog;
  const refund=mode==='refund', transfer=mode==='transfer';
  const limit=refund ? remaining(data,item) : Math.min(data.balance,1000000);
  const [form]=Form.useForm();
  const award=Form.useWatch('award',form);
  const amount=Form.useWatch('amount',form);
  const coupons=(data.awards||[]).filter(c=>c.store===item?.id&&c.status==='已发放'&&c.active==='已发布');
  const discount=coupons.find(c=>c.id===award)?.discount||0;
  const submit=({amount,description,payee,method,award})=>run(refund?'refund':transfer?'pay':'checkout',
    {id,method,award,amount:Math.round(amount*100),description,original:refund?item.id:undefined,payee:payee||item?.id}, close);
  return <Form form={form} layout="vertical" onFinish={submit} requiredMark={false}
    initialValues={{method:dialog.method||'线上支付',payee:transfer?item?.id:undefined,description:refund?'商品退回':transfer?'钱包转账':item.app}}>
    <h2>{refund?'申请退款':transfer?'转账给朋友':item.name}</h2>
    {transfer && <Form.Item name="payee" label="收款人" rules={[{required:true}]}>
      <Select placeholder="选择联系人" options={data.contacts.map(k=>({value:k,label:data.names[k]}))}/>
    </Form.Item>}
    {mode==='sale'&&<>
      <Form.Item name="method" label="支付方式">
        <Select options={['线上支付','扫码付款','碰一下','AI 付'].map(value=>({value}))}/>
      </Form.Item>
      {coupons.length>0&&<Form.Item name="award" label="可用券">
        <Select allowClear options={coupons.map(c=>({value:c.id,label:c.title+' · 减 ¥'+money(c.discount)}))}/>
      </Form.Item>}
    </>}
    <Form.Item name="amount" label={refund?'退款金额':'金额'} rules={[{required:true}]}>
      <InputNumber prefix="¥" min={0.01} max={(limit+discount)/100} precision={2} size="large" style={{width:'100%'}} placeholder="0.00"/>
    </Form.Item>
    <Form.Item name="description" label={refund?'退款原因':'备注'} rules={[{required:true,whitespace:true}]}>
      <Input maxLength={80}/>
    </Form.Item>
    {!!discount&&<p>优惠 ¥{money(discount)} · 实付 ¥{money(Math.max(0,Math.round((amount||0)*100)-discount))}</p>}
    <p>{refund?'可退金额':'可用余额'} ¥{money(limit)}　{!refund && '单笔满 500 元进入人工复核'}</p>
    <Button block size="large" type="primary" loading={busy} htmlType="submit" disabled={limit<=0||!!discount&&Math.round((amount||0)*100)<=discount}>
      {refund?'提交申请':transfer?'确认转账':'确认付款'}
    </Button>
  </Form>;
}

function remaining(data,item) {
  return item.amount-data.payments.filter(x=>x.original===item.id&&!['declined','failed'].includes(x.status))
    .reduce((n,x)=>n+x.amount,0);
}

function Merchant({shop,run,busy,data}) {
  const [scopes,choose]=useState([]);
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
      <p>{shop.provider||'西湖数字服务'} · {shop.scope||'订单查询与对账'}</p>
      {!shop.provider&&data.qualified&&<Select mode="multiple" placeholder="可增加委托范围" style={{width:'100%',marginBottom:12}}
        value={scopes} onChange={choose} options={data.scopes.map(value=>({value}))}/>}
      {shop.provider ? btn('revoke','撤销授权') : btn('grant','授权服务商',{scopes})}
      <h3>我的小程序 <Status value={shop.app_status}/></h3>
      {['draft','returned','offline'].includes(shop.app_status) ?
        <Space.Compact><Input value={app} onChange={e=>setApp(e.target.value)} maxLength={32}/>
          {btn('submit','提交审核',{app})}</Space.Compact> : <p>{shop.app}</p>}
    </>}
  </section>;
}

function Provider({data,logout,refresh,notice,run,busy}) {
  const [store,setStore]=useState(null);
  const [query,search]=useState('');
  const active=data.stores.find(s=>s.name===store) || data.stores[0];
  const rows=data.payments.filter(p=>p.name===active?.name && p.id.includes(query.trim()));
  const net=rows.filter(p=>p.status==='paid').reduce((v,p)=>v+(p.kind==='sale'?p.amount:-p.amount),0);
  return <main className="wallet">
    <header><Brand/><Space><Button onClick={refresh}>刷新</Button><Button onClick={logout}>退出登录</Button></Space></header>
    {notice}
    <section className="panel">
      <h2>{data.name} · 受托商户</h2>
      {active ? <>
        <Select value={active.name} onChange={setStore} style={{minWidth:160}} options={data.stores.map(s=>({value:s.name}))}/>
        <p>授权范围　{active.scope}</p>
        <Input.Search allowClear placeholder="按流水号查询" value={query} onChange={e=>search(e.target.value)}/>
        <h3>当前查询净额　¥{money(net)}</h3>
        {rows.map(p=><article key={p.id}>
          <p>{when(p.created)}　{kinds[p.kind]} ¥{money(p.amount)}　<Status value={p.status}/></p>
          <small>{p.id} · {p.batch?'对账批次 '+p.batch:'未对账'}</small>
        </article>)}
        {!rows.length && <Empty description="尚无相关订单"/>}
      </>:<Empty description="暂无商户授权"/>}
    </section>
    <PartnerPanel {...{data,run,busy}}/>
  </main>
}

function Wallet() {
  const {data,run,busy,refresh,notice,loading}=useService(true);
  const [dialog,open]=useState(null), [tab,setTab]=useState('全部'), [hidden,hide]=useState(false);
  const [search,filter] = useState(''), [date,onDate] = useState(''), [type,onType] = useState('');
  const close=()=>open(null);
  const logout=()=>run('logout',{},()=>{close();setTab('全部');hide(false);filter('');onDate('');onType('')});
  if(data===null) return loading;
  if(!data) return <Login {...{run,busy,notice}}/>;
  if(site==='developer'||site==='support') return <main className="wallet">
    <header><Brand/><Space>{data.actor}<Button onClick={refresh}>刷新</Button><Button onClick={logout}>退出登录</Button></Space></header>
    {notice}
    {site==='developer'?<PartnerPanel developer {...{data,run,busy}}/>:<HelpDesk {...{data,run,busy,refresh}}/>}
  </main>;
  if(data.kind==='provider') return <Provider {...{data,logout,refresh,notice,run,busy}}/>;
  const {actor,kind,names,payments,stores,shops,cases}=data;
  const personal=kind==='personal';
  const item=dialog?.item, mode=dialog?.mode;
  const transactions=payments.filter(p=>
    (!type||p.kind===type) && (!date||new Date(Date.parse(p.created.replace(' ','T')+'Z')+28800000).toISOString().startsWith(date)) &&
    [p.description,p.id,names[p.payer],names[p.payee]].some(value=>value?.includes(search.trim()))
  ).filter(p=>tab==='全部'||(tab==='退款'?p.kind==='refund':
    p.status==='paid' && (tab==='收入'?p.payee:p.payer)===actor));
  return <main className="wallet">
    <header><Brand/><Space><Button shape="circle" aria-label="刷新" icon={<ReloadOutlined/>} onClick={refresh}/>
      <span>{names[actor]}</span><Button onClick={logout} loading={busy}>退出登录</Button></Space></header>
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
      {personal ? <MiniPrograms {...{data,open,run}}/>:<><Merchant shop={stores[0]} {...{data,run,busy}}/>
        {stores[0].status==='signed'&&<><PartnerPanel {...{data,run,busy}}/><Statement data={data}/></>}</>}
      <section className="panel"><h2>我的服务</h2>
        <Space wrap style={{marginBottom:14}}>
          <Button onClick={()=>open({mode:'paymentCode'})}>{personal?'付款码':'门店收款'} {data.codes.length?'· 待处理':''}</Button>
          {personal&&<Button onClick={()=>open({mode:'assistant'})}>钱包助手</Button>}
          <Button onClick={()=>open({mode:'inbox'})}>消息 · {data.messages.filter(m=>!m.opened).length}</Button>
          {personal&&<Button onClick={()=>open({mode:'rewards'})}>会员卡包 · {data.total} 分</Button>}
        </Space>
        {personal&&<Flex wrap gap={8} style={{marginBottom:16}}>
          {['日常缴费','本地生活','交通出行','市民服务','共同收支','财富','蚂蚁保','芝麻信用','公益','orders'].map(initial=>
            <Button key={initial} onClick={()=>open({mode:'life',initial})}>{initial==='orders'?'服务订单':initial}</Button>)}
        </Flex>}
        {personal&&<button className="row" onClick={()=>open({mode:'bank'})}><i><BankOutlined/></i>信用与银行服务
          <span className="push">分期与还款 →</span></button>}
        <button className="row" onClick={()=>open({mode:'account'})}><i><BankOutlined/></i>账户服务
          <span className="push">办理进度 · {data.requests.length} →</span></button>
        <button className="row" onClick={()=>open({mode:'support'})}><i><CustomerServiceOutlined/></i>客户服务
          <span className="push">{cases.length} 条记录 →</span></button>
        <a className="row" href="/services"><i><BankOutlined/></i>支付宝服务目录<span className="push">查看 →</span></a>
      </section>
    </div><section id="bills" className="panel">
      <h2>交易账单</h2><Segmented block value={tab} options={['全部','收入','支出','退款']} onChange={setTab}/>
      <Space wrap style={{marginBlock:14}}>
        <Input allowClear placeholder="商户、摘要或流水号" value={search} onChange={e=>filter(e.target.value)}/>
        <Input type="date" aria-label="交易日期" value={date} onChange={e=>onDate(e.target.value)}/>
        <Select allowClear placeholder="交易类型" style={{minWidth:125}} value={type||undefined} onChange={onType}
          options={Object.entries(kinds).map(([value,label])=>({value,label}))}/>
      </Space>
      {!transactions.length && <Empty description="尚无相关交易"/>}
      {transactions.map(p=>{
        const incoming=p.payee===actor;
        return <button className="row" key={p.id} onClick={()=>open({mode:'receipt',item:p})}>
          <i>{p.kind==='transfer'?<SwapOutlined/>:<WalletOutlined/>}</i>
          <div><b>{party(names,incoming?p.payer:p.payee)} · {kinds[p.kind]}</b><small>{when(p.created)}</small></div>
          <div className="push"><b className={incoming && p.status==='paid'?'positive':''}>{incoming?'+':'−'}{money(p.amount)}</b>
            <small><Status value={p.status}/></small></div>
        </button>
      })}
    </section></div>
    <footer>仅限演示 · 非官方支付服务 · 所有款项均为仿真资金</footer>
    <Modal open={!!dialog} footer={null} onCancel={close} destroyOnHidden width={mode==='life'?760:490}>
      {['transfer','refund','sale'].includes(mode) && <Cashier key={mode} {...{data,run,dialog,close,busy}}/>}
      {['account','invoice','split'].includes(mode) && <Requests {...{data,run,busy,refresh,item,close}} kind={mode==='account'?null:mode}/>}
      {mode==='assistant'&&<Assistant {...{data,run,busy,open}}/>}
      {mode==='inbox'&&<Inbox {...{data,run,busy}}/>}
      {mode==='paymentCode'&&<PaymentCode {...{data,run,busy,refresh}}/>}
      {mode==='rewards'&&<Rewards {...{data,run,busy}}/>}
      {mode==='life'&&<Life initial={dialog.initial} {...{data,run,busy,refresh}}/>}
      {mode==='bank'&&<Banking {...{data,run,busy}}/>}
      {mode==='receive' && <div className="receive"><h2>{names[actor]} · 模拟收款码</h2>
        <QRCode value={'emuvista://wallet/'+actor}/><p>在其他仿真钱包中输入收款码 <b>{actor}</b></p></div>}
      {mode==='code' && <Form onFinish={({code})=>{
        const id=code.trim().replace('emuvista://wallet/','');
        const shop=shops.find(s=>s.id===id);
        if(shop) open({mode:'sale',item:shop,method:'扫码付款'});
        else if(data.contacts.includes(id)) open({mode:'transfer',item:{id}});
        else open({mode:'code',error:true});
      }}><h2>输入收款码</h2><Form.Item name="code" rules={[{required:true}]}><Input placeholder="仅限仿真钱包"/></Form.Item>
        {dialog.error && <p>未找到可用的收款方</p>}<Button htmlType="submit" type="primary">核对收款方</Button></Form>}
      {mode==='receipt' && <>
        <h2>{kinds[item.kind]} ¥{money(item.amount)}</h2>
        <Status value={item.status}/><p>{party(names,item.payer)} → {party(names,item.payee)}</p>
        {data.terms.filter(t=>t.sale===item.id).map(t=><p key={t.sale}>{t.method} · 原价 ¥{money(t.gross)} · 优惠 ¥{money(t.discount)}</p>)}
        <p>{item.description}</p><small>流水号　{item.id}</small>
        {item.original && <small>原交易　{item.original}</small>}
        <p>{item.batch?'已对账 · 批次 '+item.batch:when(item.created)}</p>
        <Space wrap>
          {personal && item.status==='paid' && item.kind==='sale' && remaining(data,item)>0 &&
            <Button onClick={()=>open({mode:'refund',item})}>申请退款</Button>}
          {personal && item.status==='pending' && item.payer===actor && ['sale','transfer'].includes(item.kind) &&
            <Button loading={busy} onClick={()=>run('retry',{id:item.id},close)}>核实并重试</Button>}
          {!personal&&item.kind==='sale'&&item.status==='paid'&&<Button loading={busy}
            onClick={()=>run('request',{id:newId(),kind:'fee',original:item.id},close)}>
            结算服务费 ¥{money(Math.max(1,Math.round(item.amount*0.006)))} 并申请发票</Button>}
          {!personal&&item.kind==='refund'&&item.status==='requested'&&[true,false].map(approve=>
            <Button key={String(approve)} loading={busy} onClick={()=>run('aftersale',{id:item.id,approve},close)}>
              {approve?'同意退款':'拒绝退款'}</Button>)}
          {item.kind==='sale' && item.status==='paid' && remaining(data,item)>0 &&
            <Button onClick={()=>open({mode:personal?'invoice':'split',item})}>{personal?'申请发票':'申请分账'}</Button>}
          <Button onClick={()=>open({mode:'support',item})}>咨询此笔交易</Button>
        </Space>
      </>}
      {mode==='support' && <><h2>客户服务</h2>
        {item && <p>交易 {item.id}</p>}
        <Form initialValues={{message:dialog.question}} onFinish={({message})=>run('case',{message,id:item?.id},close)}>
          <Form.Item name="message" rules={[{required:true,whitespace:true}]}><Input.TextArea maxLength={300} placeholder="请输入问题，不要填写真实个人资料"/></Form.Item>
          <Button loading={busy} type="primary" htmlType="submit">提交咨询</Button>
        </Form>
        {cases.map(c=><article key={c.id}><h3>工单 #{c.id}</h3>{c.message}<p>{c.reply||'等待客服处理'}</p></article>)}
      </>}
    </Modal>
  </main>
}
mount(Wallet);
