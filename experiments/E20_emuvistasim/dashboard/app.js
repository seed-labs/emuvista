const byId = id => document.getElementById(id);
const statuses = {starting:'启动中', running:'思考或行动中', calling_tool:'调用工具中', resting:'休息中',
  recovering:'等待重试', failed:'失败', completed:'已完成', stopped:'已停止', not_started:'尚未启动',
  unavailable:'无法读取', container_paused:'容器已暂停', unchanged:'已是该状态', success:'成功', error:'错误', denied:'已拒绝',
  walking:'行走中', arrived:'已到达', blocked:'受阻', superseded:'已改道', interrupted:'已中断', suspended:'已挂起', unknown:'未知'};
const monitorClock = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', hourCycle: 'h23', hour: '2-digit', minute: '2-digit', second: '2-digit'
});
function clock(value) {
  if (value == null || value === '') return '—';
  const instant = new Date(typeof value === 'number' ? value * 1000 : value);
  return Number.isNaN(instant.getTime()) ? '—' : monitorClock.format(instant);
}
function row(values) {
  const tr = document.createElement('tr');
  for (const value of values) {
    const td = document.createElement('td');
    if (value instanceof Node) td.append(value);
    else td.textContent = value ?? '—';
    tr.append(td);
  }
  return tr;
}
function payload(value) {
  const pre = document.createElement('pre');
  pre.textContent = typeof value === 'string' ? value : JSON.stringify(value, null, 2) ?? '—';
  return pre;
}
function actionLabel(call) {
  const command = call.arguments?.command;
  return call.tool === 'game.command' && typeof command === 'string' && command.trim()
    ? command.trim() : call.tool;
}
const lastBags = new Map();
function inventory(agent) {
  const bag = document.createElement('div');
  bag.className = 'bag';
  if (!Array.isArray(agent.inventory)) {
    lastBags.delete(agent.name);
    bag.textContent = agent.inventory_status === 'not_joined' ? '尚未接入' : '暂时无法读取';
    return bag;
  }

  const counts = new Map();
  for (const name of agent.inventory) counts.set(name, (counts.get(name) || 0) + 1);
  const previous = lastBags.get(agent.name);
  const now = Date.now();
  const current = new Map();
  bag.textContent = agent.inventory.length ? agent.inventory.length + ' 件' : '空';
  for (const [name, count] of counts) {
    const old = previous?.get(name);
    const added = previous && count > (old?.count || 0);
    const until = added ? now + 8000 : old?.until;
    current.set(name, {count, until});
    const item = document.createElement('span');
    item.className = 'bag-item';
    item.textContent = count > 1 ? name + ' ×' + count : name;
    if (until > now) {
      item.classList.add('new');
      item.title = '最近新增';
    }
    bag.append(item);
  }
  lastBags.set(agent.name, current);
  return bag;
}
async function refresh() {
  try {
    const response = await fetch('/api/state', {cache:'no-store', signal:AbortSignal.timeout(10000)});
    if (!response.ok) throw Error('HTTP ' + response.status);
    const state = await response.json();
    byId('updated').textContent = state.error || (state.updated ? '更新时间 ' + clock(state.updated) : '正在读取运行状态…');
    byId('agents').replaceChildren(...state.agents.map(a =>
      row([a.display_name, inventory(a), statuses[a.status] || a.status, a.cycle, clock(a.wake_at), a.error])));
    const calls = state.agents.flatMap(a => a.calls.map(call => ({name:a.display_name, call})));
    calls.sort((a,b) => (b.call.timestamp || '').localeCompare(a.call.timestamp || ''));
    byId('calls').replaceChildren(...calls.slice(0,100).map(({name,call}) => {
      const status = call.status === 'running' ? '调用中' : statuses[call.status] || call.status;
      const action = document.createElement('span');
      action.textContent = actionLabel(call) ?? '—';
      action.title = call.tool ?? '';
      return row([clock(call.timestamp), name, action, payload(call.arguments), status,
        call.duration_ms == null ? '—' : call.duration_ms + ' ms',
        payload(call.error ?? call.result ?? call.summary)]);
    }));
    byId('empty').hidden = calls.length > 0;
    byId('tools').hidden = !calls.length;
  } catch (error) {
    byId('updated').textContent = '监控连接失败，正在重试 · ' + error.message;
  } finally { setTimeout(refresh, 2000); }
}
refresh();
