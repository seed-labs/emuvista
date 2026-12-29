'use strict';
const $ = id => document.getElementById(id);
const escape = text => String(text ?? '').replace(/[&<>"']/g, c =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[c]);
const labels = {dsh:'DSH 员工', legacy:'旧调度记录', customer:'顾客发起'};
const phases = {active:'处理中', calling:'调用工具', waiting:'等待唤醒', starting:'启动中',
  failed:'运行失败', stopped:'已停止', unknown:'状态未知', unreadable:'日志不可读', none:'未配置'};
const eventLabels = {run_started:'启动 DSH',resident_started:'会话就绪',waking:'唤醒',
  resting:'等待唤醒',tool_started:'开始调用',tool_finished:'调用成功',tool_failed:'调用失败',
  run_failed:'运行失败',run_finished:'结束运行',moment_completed:'完成本轮',moment_failed:'本轮失败',
  device_notification:'设备通知',notification_failed:'通知失败',reminder_received:'收到提醒',
  soul_error:'AgentSoul 更新失败',soul_stimulus:'AgentSoul 唤醒'};
const kinds = {request:'内部申请', release:'研发发布', asset:'设备领用'};
const sectionNames = {overview:'员工动态', people:'员工动态', sessions:'DSH 事件', queue:'事项队列', activity:'业务流水'};
const hour = 3600;
const pageSize = 10;
let data, people, actions, pending, sessions, tab, page = 0, selected;
const date = t => t ? new Date((t + 8*hour)*1000).toISOString().slice(5,19).replace('T',' ') : '—';
const clock = t => date(t).slice(-8);
const duration = seconds => seconds < 60 ? '不足 1 分钟' :
  (seconds >= hour ? Math.floor(seconds/hour)+' 小时 ' : '') + Math.floor(seconds%hour/60)+' 分';
const name = id => escape(people.get(id)?.name ?? (id ? id.toUpperCase() : '—'));
const badge = (text, tone='') => `<span class="badge ${tone}">${escape(text)}</span>`;
const decision = event => badge(labels[event.decision] ?? '其他', labels[event.decision] ? event.decision : '');
const num = (items, test) => items.filter(test).length;
const split = list => ['dsh','legacy'].map(source=>num(list,e=>e.decision===source));
const agent = id => data.agents[id] || {state:'none',events:[]};
const phase = id => badge(phases[agent(id).state],agent(id).state);
const failed = item => item.event.endsWith('_failed') || item.event === 'soul_error';
const runtimeEvent = item => badge(eventLabels[item.event],failed(item)?'failed':'waiting');
const isStaff = e => people.has(e.actor);
const taskOf = e => ['task','step'].includes(e.kind) ? data.tasks.find(t=>t.id===e.reference) : null;
const source = e => ({task:'事项',step:'事项',invite:'会议',respond:'会议',statement:'邮件',read:'邮件',send:'邮件',
  report:'邮件',case:'工单',support:'工单',assign:'工单'})[e.kind] || '记录';
const longWait = t => t.open && data.asOf - t.updated >= hour;
const elapsed = t => (t.open ? data.asOf : t.updated) - t.created;

function updateOverview() {
  const recent = actions.filter(e=>data.asOf-e.at< hour);
  const agents = Object.values(data.agents);
  const working = num(agents,a=>['active','calling'].includes(a.state));
  const waiting = num(agents,a=>a.state==='waiting');
  const nErrors = num(sessions,failed);
  const calls = num(sessions,e=>['tool_finished','tool_failed'].includes(e.event));
  const stats = [
    ['DSH 处理中',agents.length?working+`<span> / ${agents.length} 人</span>`:'—',
      agents.length?`等待唤醒 ${waiting} 人 · 运行失败 ${num(agents,a=>a.state==='failed')} 人`:'旧部署未配置 DSH'],
    ['近期 DSH 失败事件',agents.length?nErrors:'—',`工具调用失败 ${num(sessions,e=>e.event==='tool_failed')} / ${calls} 次`],
    ['近 24 小时员工操作',actions.length,`近 1 小时 ${recent.length} 次 · ${new Set(recent.map(e=>e.actor)).size} 人`],
    ['未办结事项',pending.length,`当前状态超过 1 小时 ${num(pending,longWait)} 单`],
  ];
  $('stats').innerHTML=stats.map(([title,n,hint])=>`<div class="panel stat">${title}<b>${n}</b><small>${hint}</small></div>`).join('');
  $('headcount').textContent=people.size;
  $('pending').textContent=pending.length;
  const metrics=[
    ['交易抽查',num(actions,e=>e.kind==='statement')],
    ['工作汇报',num(actions,e=>e.kind==='report')],
    ['咨询已回复',data.cases.answered+' / '+data.cases.total],
    ['投递已归档',data.applications.filed+' / '+data.applications.total],
  ];
  $('outcomes').innerHTML='<strong>近 24 小时业务</strong>'+metrics.map(([k,v])=>`<span>${k}<b>${v}</b></span>`).join('');
  trend();
  breakdown();
}

function trend() {
  const last = Math.floor(data.asOf/hour);
  const buckets = Array.from({length:24},(_,i)=>{
    const start = (last-23+i)*hour;
    const part = actions.filter(e=>e.at>=start && e.at<start+hour);
    return {start, part, counts:split(part)};
  });
  const max = Math.max(4,Math.ceil(Math.max(...buckets.map(b=>b.part.length))/4)*4);
  const width = Math.max(260,$('plot').clientWidth);
  const step = (width-34)/24;
  const ticks = [0,1,2,3,4].map(i=>`<line x1="27" x2="${width}" y1="${141-i*32}" y2="${141-i*32}"/>
    <text x="20" y="${145-i*32}" text-anchor="end">${i*max/4}</text>`);
  const describe = b=>`${date(b.start).slice(0,11)} · ${b.part.length} 次操作 · DSH ${b.counts[0]} · 旧调度 ${b.counts[1]}`;
  const bars = buckets.map((bucket,i)=>{
    const x=28+i*step;
    let y=141;
    const rects=bucket.counts.map((n,j)=>{
      const h=n*128/max;
      y-=h;
      return `<rect class="${['dsh','legacy'][j]}" x="${x+step*.15}" y="${y}" width="${step*.7}" height="${h}" rx="1"/>`;
    });
    const tick = (23-i)%(width>500?3:6)===0 ?
      `<text x="${x+step/2}" y="160" text-anchor="middle">${clock(bucket.start).slice(0,2)}时</text>` : '';
    return `<g tabindex="0" aria-label="${describe(bucket)}">${rects.join('')}${tick}<rect class="hit" x="${x}" width="${step}" height="147"/></g>`;
  });
  $('plot').innerHTML=`<svg role="group" aria-label="各小时操作来源">${ticks.join('')}${bars.join('')}</svg>`;
  const show = i=>$('readout').textContent=describe(buckets[i]);
  $('plot').querySelectorAll('g').forEach((g,i)=>g.onfocus=g.onmouseenter=()=>show(i));
  $('plot').onmouseleave=()=>show(23);
  show(23);
}

function breakdown() {
  const since=data.asOf-Number($('hours').value)*hour;
  const submitted=actions.filter(e=>e.kind==='task' && e.at>since);
  const parts=[...new Set(data.people.map(p=>p.department))].map(dept=>{
    const rows=submitted.filter(e=>people.get(e.actor).department===dept);
    return {dept,n:rows.length,counts:split(rows)};
  });
  const max=Math.max(...parts.map(p=>p.n),1);
  const totals=Object.entries(kinds).map(([k,v])=>`${v} <b>${num(data.tasks,t=>t.created>since&&t.kind===k)}</b>`).join('　');
  const bars=parts.map(({dept,n,counts})=>{
    let x=0;
    const rects=counts.map((v,j)=>{
      const w=v*100/max;
      const left=x; x+=w;
      return `<rect class="${['dsh','legacy'][j]}" x="${left}%" width="${w}%" height="9"/>`;
    });
    const hint=`DSH ${counts[0]} · 旧调度 ${counts[1]}`;
    return `<div class="breakdown" title="${hint}"><span>${escape(dept)}</span><svg aria-label="${hint}">${rects.join('')}</svg><b>${n}</b></div>`;
  });
  $('mix').innerHTML=`<p>${totals}</p>${bars.join('')}<div class="caption">仅计新提交的事项 · 颜色对应左图决策来源</div>`;
}

const filters = {
  people:[['','全部员工'],['active','DSH 处理中'],['failed','近期出现失败'],['waiting','有待办']],
  sessions:[['','所有事件'],['tools','工具调用'],['failed','失败事件']],
  queue:[['','未办结'],['slow','状态未变超 1 小时'],['done','近 24 小时办结'],['all','全部可见事项']],
  activity:[['','所有来源'], ...Object.entries(labels)],
};
const columns = {
  people:['员工 / 部门','DSH 状态','最近 DSH 事件','最近业务','待办'],
  sessions:['时间','员工','事件','工具','耗时'],
  queue:['事项','提交人 → 经办人','状态','状态持续','总耗时'],
  activity:['时间','经办人','操作 / 关联记录','业务摘要','来源'],
};
function setOptions(el,items) {
  el.replaceChildren(...items.map(([val,title])=>new Option(title,val)));
}
function navigate() {
  const hash=location.hash.slice(1);
  const route=Object.hasOwn(sectionNames,hash)?hash:'overview';
  tab=route==='overview'?'people':route;
  $('overview').hidden=route!=='overview';
  document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('active',a.hash==='#'+route));
  $('section-name').textContent=sectionNames[route];
  $('detail-label').textContent={people:'员工档案',sessions:'DSH 事件详情',queue:'事项详情',activity:'操作详情'}[tab];
  $('thead').innerHTML='<tr>'+columns[tab].map(c=>`<th>${c}</th>`).join('')+'</tr>';
  setOptions($('filter'),filters[tab]);
  $('search').value=$('dept').value='';
  reset();
  if (data && route==='overview') trend();
  window.scrollTo(0,0);
}
function records() {
  const f=$('filter').value;
  if(tab==='sessions')return sessions.filter(e=>!f || (f==='failed'?failed(e):e.event.startsWith('tool_')))
    .map(e=>({id:e.id,dept:people.get(e.actor)?.department,
      q:[e.actor,people.get(e.actor)?.name,eventLabels[e.event],e.tool],
      cells:[`${clock(e.at)}<small>${date(e.at).slice(0,5)}</small>`,name(e.actor),runtimeEvent(e),
        escape(e.tool||'—'),e.ms==null?'—':e.ms+' ms'],session:e}));
  if(tab==='people')return data.people.map(p=>{
    const log=actions.filter(e=>e.actor===p.id);
    const todo=pending.filter(t=>t.assignee===p.id);
    const dsh=agent(p.id);
    return {...p,log,todo,dsh,last:dsh.events[0]};
  }).filter(p=>!f || (f==='waiting'?p.todo.length:f==='active'?['active','calling'].includes(p.dsh.state):p.dsh.events.some(failed)))
    .map(p=>({id:p.id,dept:p.department,q:[p.name,p.title,p.department,p.id,p.log[0]?.summary],
      cells:[`<b>${name(p.id)}</b><small>${escape(p.department)}</small>`,phase(p.id),
        p.last?`${eventLabels[p.last.event]}<small>${date(p.last.at)}</small>`:'—',
        p.log.length?`${escape(p.log[0].action)}<small>${date(p.log[0].at)}</small>`:'—',
        p.todo.length?badge(p.todo.length,p.todo.some(longWait)?'amber':''):'—'],person:p}));
  if(tab==='queue')return data.tasks.filter(t=>f==='all'||(f==='done'?!t.open:f==='slow'?longWait(t):t.open))
    .sort((a,b)=>elapsed(b)-elapsed(a)).map(t=>({id:t.id,dept:people.get(t.assignee)?.department,
      q:['#'+t.id,t.title,t.status,t.owner,t.assignee,people.get(t.owner)?.name,people.get(t.assignee)?.name],
      cells:[`<b>#${t.id} · ${kinds[t.kind]||'事项'}</b><small class="clip">${escape(t.title)}</small>`,
        `${name(t.owner)} → ${name(t.assignee)}`,badge(t.status,longWait(t)?'amber':''),
        t.open?duration(data.asOf-t.updated):'—',duration(elapsed(t))],task:t}));
  return data.events.filter(e=>!f||e.decision===f).map(e=>({id:e.id,dept:people.get(e.actor)?.department,
    q:[e.actor,people.get(e.actor)?.name,e.summary,e.action,source(e)+' #'+e.reference],
    cells:[`${clock(e.at)}<small>${date(e.at).slice(0,5)}</small>`,name(e.actor),
      `${escape(e.action)}<small>${source(e)} #${e.reference}</small>`,`<span class="clip">${escape(e.summary)}</span>`,decision(e)],event:e}));
}

function info(fields) {
  return '<dl>'+fields.map(([k,v])=>`<dt>${k}</dt><dd>${v}</dd>`).join('')+'</dl>';
}
function timeline(rows) {
  return rows.map(e=>`<div class="entry"><b>${escape(e.action)}</b> · ${name(e.actor)}
    <p>${escape(e.summary)} · ${source(e)} #${e.reference}</p><small>${date(e.at)} · ${labels[e.decision]||'其他'}</small></div>`).join('')
    || '<div class="muted">近 24 小时无记录</div>';
}
function inspect(row) {
  if(!row) return '<div class="empty">暂无可查看的记录</div>';
  if(row.session) {
    const event=row.session;
    return `<h2>${name(event.actor)} · ${eventLabels[event.event]}</h2>`+
      info([['时间',date(event.at)],['当前状态',phase(event.actor)],['工具',escape(event.tool||'—')],
        ['耗时',event.ms==null?'—':event.ms+' ms']])+
      '<p class="muted">仅展示运行事件。请在业务流水中查看实际办理结果。</p>';
  }
  if(row.person) {
    const p=row.person;
    const own=pending.filter(t=>t.owner===p.id);
    return `<h2>${name(p.id)} ${p.enabled===false?badge('已停用或调岗','amber'):''}</h2>
      <p>${escape(p.id.toUpperCase())} · ${escape(p.department)} · ${escape(p.title)}</p>`+
      info([['直属上级',name(p.manager)],['DSH 状态',phase(p.id)],['近 24 小时业务',p.log.length+' 次'],
        ['待本人处理',p.todo.length+' 单'],['等候他人处理',own.length+' 单']])+
      (p.last?'<h3>最近 DSH 事件</h3>'+p.dsh.events.slice(0,4).map(e=>
        `<p>${runtimeEvent(e)} ${escape(e.tool||'')} <small>${date(e.at)}</small></p>`).join(''):'')+
      (p.todo.length+own.length?'<h3>未办结事项</h3>':'')+
      [...p.todo,...own].map(t=>`<p>#${t.id} ${escape(t.title)}<br><small>${escape(t.status)} · 经办人 ${name(t.assignee)} · ${duration(elapsed(t))}</small></p>`).join('')+
      '<h3>最近业务操作</h3>'+timeline(p.log.slice(0,5));
  }
  const event=row.event;
  const t=row.task || taskOf(event);
  let html=event?`<h2>${escape(event.action)} · ${name(event.actor)}</h2><p>${escape(event.summary)}</p>`+
    info([['操作时间',date(event.at)],['来源',decision(event)],['关联记录',source(event)+' #'+event.reference]]):'';
  if(t) {
    const later=data.tasks.filter(other=>other.assignee===t.assignee && other.created>t.created &&
      !other.open && other.updated<(t.open?data.asOf:t.updated)).length;
    if(!event)html+=`<h2>#${t.id} · ${escape(t.title)}</h2>`;
    html+=info([['提交人',name(t.owner)],['经办人',name(t.assignee)],['提交时间',date(t.created)],
      ['最近变更',date(t.updated)],['当前状态',badge(t.status,longWait(t)?'amber':'')],['总耗时',duration(elapsed(t))]]);
    if(later)html+=`<p>近 24 小时，同一经办人有 ${later} 笔较晚提交的事项先行办结。</p>`;
  }
  const group=e=>e.reference===(t?t.id:event.reference) && source(e)===(t?'事项':source(event));
  return html+'<h3>近 24 小时关联操作</h3>'+timeline(data.events.filter(group).reverse());
}

function renderTable() {
  if (!data) return;
  const q=$('search').value.trim().toLowerCase(), department=$('dept').value;
  const result=records().filter(r=>(!department||r.dept===department) && (!q||r.q.join(' ').toLowerCase().includes(q)));
  const pages=Math.max(1,Math.ceil(result.length/pageSize));
  page=Math.min(pages-1,Math.max(0,page));
  const visible=result.slice(page*pageSize,(page+1)*pageSize);
  const current=result.find(r=>r.id===selected) || visible[0];
  $('rows').innerHTML=visible.map(r=>`<tr tabindex="0" data-id="${escape(r.id)}" class="${r===current?'selected':''}">
      ${r.cells.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('') ||
      '<tr><td colspan="5" class="empty">没有匹配的记录</td></tr>';
  $('count').textContent='共 '+result.length+' 条';
  $('page').textContent=(page+1)+' / '+pages;
  $('prev').disabled=page===0;
  $('next').disabled=page+1===pages;
  $('detail').innerHTML=inspect(current);
  function select(row) {
    selected=visible.find(r=>String(r.id)===row.dataset.id).id;
    renderTable();
    if(window.innerWidth<=990)$('detail').scrollIntoView({block:'start'});
  }
  for(const row of $('rows').querySelectorAll('tr[data-id]')) {
    row.onclick=()=>select(row);
    row.onkeydown=e=>{if(e.key==='Enter')select(row)};
  }
}
function reset(){page=0;selected=null;renderTable()}
$('hours').onchange=breakdown;
$('search').oninput=$('filter').onchange=$('dept').onchange=reset;
$('prev').onclick=()=>{page--;selected=null;renderTable()};
$('next').onclick=()=>{page++;selected=null;renderTable()};
window.onhashchange=navigate;
window.onresize=()=>{if(data&&!$('overview').hidden)trend()};

function show(state) {
  data=state;
  people=new Map(data.people.map(p=>[p.id,p]));
  sessions=Object.entries(data.agents).flatMap(([actor,{events}])=>
    events.map((e,i)=>({...e,actor,id:[actor,e.at,e.event,events.length-i].join('-')}))).sort((a,b)=>b.at-a.at);
  actions=data.events.filter(isStaff);
  pending=data.tasks.filter(t=>t.open);
  const oldDept=$('dept').value;
  setOptions($('dept'),[['','全部部门'],...[...new Set(data.people.map(p=>p.department))].map(d=>[d,d])]);
  if([...$('dept').options].some(o=>o.value===oldDept))$('dept').value=oldDept;
  const live=data.runtime==='running';
  $('status').classList.toggle('live',live);
  $('status').textContent={running:'业务服务运行中',stopped:'业务服务已停止 · 历史快照',unknown:'服务状态未知 · 历史快照'}[data.runtime];
  $('asof').textContent='最近业务 '+date(data.latest)+' · 北京时间';
  $('content').hidden=false;
  updateOverview();
  renderTable();
}
async function refresh(){
  try {
    const response=await fetch('/api/state',{cache:'no-store'});
    if(!response.ok)throw new Error('unavailable');
    show(await response.json());
    $('warning').hidden=true;
  } catch(error) {
    console.error(error);
    $('warning').textContent='暂时无法读取业务记录。请确认工作台已初始化，页面会自动重试。';
    $('warning').hidden=false;
  } finally {
    setTimeout(refresh,5000);
  }
}
navigate();
refresh();
