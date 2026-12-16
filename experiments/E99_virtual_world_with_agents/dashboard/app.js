const $ = id => document.getElementById(id);
const labels = {
  running: 'Thinking or acting', starting: 'Starting', resting: 'Resting', recovering: 'Retrying later',
  container_paused: 'Container paused', completed: 'Stopped normally', failed: 'Failed', stopped: 'Stopped',
  not_started: 'Not started', unavailable: 'Unavailable', success: 'Success', error: 'Error', denied: 'Denied'
};
let state = {agents:[]}, selectedAgent = null, selectedCall = null, filterNames = '', filterTools = '';
function node(tag, cls, text) { const el = document.createElement(tag); if (cls) el.className = cls; if (text !== undefined) el.textContent = text; return el; }
function title(identity) { return state.agents.find(agent=>agent.name===identity)?.display_name || identity || '—'; }
function badge(status) { return node('span', 'status ' + status, labels[status]); }
function clock(value) { if (!value) return 'Not recorded'; const date = new Date(value); return Number.isNaN(date.getTime()) ? 'Not recorded' : date.toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}); }
function duration(call) {
  return call.duration_ms < 1000 ? call.duration_ms + ' ms' : (call.duration_ms / 1000).toFixed(1) + ' s';
}
function allCalls() {
  return state.agents.flatMap(agent => agent.calls).sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp));
}
const systemNames = {
  email: 'Email', payment: 'Payment', bank: 'Banking', shop: 'Marketplace',
  cloud: 'Cloud drive', chat: 'Chat', stock: 'Stocks',
  world: 'World discovery', network: 'Network', life: 'Life'
};
function namespace(call) { return call.tool.split('.')[0]; }
function number(value) {
  return value === undefined || value === null || value === '' || !Number.isFinite(Number(value)) ?
    'Not observed' : Number(value).toLocaleString([], {maximumFractionDigits: 8});
}
function openCall(call) {
  selectedCall = call.call_id;
  $('agent-filter').value = call.agent;
  $('service-filter').value = namespace(call);
  $('tool-filter').value = '';
  $('errors-only').checked = false;
  renderSystems();
  renderCalls();
  document.querySelector('.call-inspector').scrollIntoView({behavior: 'smooth', block: 'start'});
}
function activityRow(call, heading, body) {
  const row = node('button', 'business-event');
  row.type = 'button';
  const top = node('div', 'business-event-heading');
  top.append(node('strong', '', heading), badge(call.status));
  row.append(top, node('small', 'business-meta',
    title(call.agent) + ' · ' + call.tool + ' · ' + clock(call.timestamp)));
  if (body) row.append(node('p', 'business-text', body));
  if (call.error) row.append(node('p', 'business-error', call.error));
  row.addEventListener('click', () => openCall(call));
  return row;
}
function feed(id, rows, empty) {
  $(id).replaceChildren(...rows);
  if (!rows.length) $(id).append(node('p', 'business-empty', empty));
}
function renderSystems() {
  const calls = allCalls();
  const configured = new Set(state.agents.flatMap(agent => agent.tools.map(tool => tool.split('.')[0])));
  for (const name of ['shop', 'chat', 'cloud', 'stock']) {
    $(name + '-panel').classList.toggle('hidden', !configured.has(name));
  }
  $('business-panels').classList.toggle('hidden', !configured.has('chat') && !configured.has('cloud'));
  const applications = new Map(['email', 'payment', 'bank', 'shop', 'cloud', 'chat', 'stock']
    .map(name => [name, systemNames[name]]));
  for (const agent of state.agents) {
    for (const provider of agent.providers) {
      if (agent.tools.includes(provider.id) && provider.namespace === 'bank') {
        applications.set(provider.id, provider.name);
      }
    }
  }
  const namespaces = [...new Set([...configured, ...calls.map(namespace)])].sort();
  const previous = $('service-filter').value;
  $('service-filter').replaceChildren(new Option('All systems', ''),
    ...namespaces.map(name => new Option(applications.get(name) || systemNames[name] || name, name)));
  $('service-filter').value = namespaces.includes(previous) ? previous : '';
  $('systems').replaceChildren(...[...applications.keys()].filter(name => configured.has(name)).map(name => {
    const matching = calls.filter(call => namespace(call) === name);
    const errors = matching.filter(call => call.status !== 'success').length;
    const card = node('button', 'system-card' + (previous === name ? ' selected' : ''));
    card.type = 'button';
    card.setAttribute('aria-pressed', String(previous === name));
    card.append(node('strong', '', applications.get(name)), node('span', 'system-count', String(matching.length)),
      node('small', '', `${matching.length - errors} successful · ${errors} failed`),
      node('small', '', matching.length ? 'Recorded calls' : 'Tools available; no calls yet'));
    card.addEventListener('click', () => {
      $('service-filter').value = $('service-filter').value === name ? '' : name;
      $('tool-filter').value = '';
      selectedCall = null;
      renderSystems();
      renderCalls();
    });
    return card;
  }));
}
function memoryUsage(bytes) {
  if (bytes >= 1024 ** 3) return (bytes / 1024 ** 3).toFixed(2) + ' GiB';
  if (bytes >= 1024 ** 2) return (bytes / 1024 ** 2).toFixed(1) + ' MiB';
  if (bytes >= 1024) return (bytes / 1024).toFixed(1) + ' KiB';
  return bytes + ' B';
}
function renderResources() {
  const resources = state.resources;
  const containers = resources?.containers || [];
  const measured = resources && !resources.error && (containers.length || !resources.running);
  $('resource-cpu').textContent = measured && resources.cpu_percent !== null ?
    resources.cpu_percent.toFixed(2) + '%' : '—';
  $('resource-memory').textContent = measured ? memoryUsage(resources.memory_bytes) : '—';
  $('resource-status').textContent = resources?.error || (resources ?
    (resources.running ? containers.length + ' of ' + resources.running + ' running containers sampled' :
      'No running containers') + ' · ' + clock(resources.updated) : 'Waiting for resource samples');
  const field = $('resource-sort').value;
  const rows = [...containers].sort((a, b) => (b[field] ?? -1) - (a[field] ?? -1) ||
    a.service.localeCompare(b.service));
  $('resource-containers').replaceChildren(...rows.map(container => {
    const row = node('tr');
    row.append(node('td', 'mono', container.service),
      node('td', 'number mono', container.cpu_percent === null ? '—' : container.cpu_percent.toFixed(2) + '%'),
      node('td', 'number mono', memoryUsage(container.memory_bytes)));
    return row;
  }));
}
function chatName(identity) {
  const registration = allCalls().find(call => call.tool === 'chat.register' &&
    call.status === 'success' && call.result?.user === identity);
  return registration ? title(registration.agent) : title(identity);
}
function chatText(content) {
  if (typeof content === 'string') return content;
  return content?.txt || JSON.stringify(content ?? '');
}
function chatMessages(call) {
  if (call.tool === 'chat.send') return [{from: title(call.agent),
    topic: call.result?.recipient || call.arguments?.recipient, content: call.arguments?.text}];
  return Array.isArray(call.result?.messages) ? call.result.messages : [];
}
function renderChat() {
  const calls = allCalls().filter(call => ['chat.send', 'chat.read'].includes(call.tool)).slice(0, 12);
  feed('chat-activity', calls.map(call => {
    const heading = call.tool === 'chat.send' ? 'Message to ' + chatName(call.arguments?.recipient) :
      'Read conversation ' + (call.arguments?.topic || '');
    const contents = call.status === 'success' ?
      chatMessages(call).slice(-3).map(message => chatName(message.from) + ': ' + chatText(message.content)).join('\n') : '';
    return activityRow(call, heading, contents || 'No message contents recorded.');
  }), 'No chat messages observed yet. Registration and discovery calls appear in Tool activity.');
}
function cloudDescription(call) {
  const args = call.arguments || {}, result = call.result || {};
  const parts = [args.service_id || result.service_id];
  if (args.recipient) parts.push('Shared with ' + title(args.recipient));
  const bytes = result.bytes_uploaded ?? result.bytes_downloaded;
  if (bytes !== undefined) parts.push(number(bytes) + ' bytes');
  if (result.sha256) parts.push('SHA-256 ' + result.sha256);
  return parts.filter(Boolean).join(' · ');
}
function renderCloud() {
  const actions = {'cloud.file_upload': 'Upload', 'cloud.file_download': 'Download', 'cloud.file_share': 'Share'};
  const calls = allCalls().filter(call => actions[call.tool]).slice(0, 12);
  feed('cloud-activity', calls.map(call => activityRow(call,
    actions[call.tool] + ' ' + (call.arguments?.path || call.result?.path || ''), cloudDescription(call))),
    'No file operations observed yet. Uploads, downloads and shares appear after tools run.');
}
function stockInstance(call) {
  const agent = state.agents.find(agent => agent.name === call.agent);
  return call.arguments?.instance || agent?.providers?.find(provider => provider.namespace === 'stock')?.id || 'default';
}
function snapshotCell(call, text) {
  const cell = node('td', 'snapshot-cell');
  cell.append(node('span', '', call ? text : 'Not observed'));
  if (call) {
    const link = node('button', 'observation-link', 'Observed ' + clock(call.timestamp));
    link.type = 'button';
    link.addEventListener('click', () => openCall(call));
    cell.append(link);
  }
  return cell;
}
function stockAction(call) {
  const args = call.arguments || {}, result = call.result || {};
  if (['stock.deposit', 'stock.deposit_status'].includes(call.tool)) {
    return 'Bank funding · ' + number(result.amount ?? args.amount) + ' ' + (result.currency || '') +
      ' · ' + (result.status || (call.status === 'success' ? 'Outcome not recorded' : labels[call.status]));
  }
  if (call.tool === 'stock.market') {
    return (result.symbol || args.symbol || '') + ' · Real quote ' + number(result.quote?.last_trade_price) +
      ' (' + (result.quote?.trade_status || 'not observed') + ') · Virtual bid / ask ' +
      number(result.virtual_quote?.best_bid) + ' / ' + number(result.virtual_quote?.best_ask);
  }
  return [args.bank, result.bank, result.masked_card, result.status].filter(Boolean).join(' · ');
}
function renderStock() {
  const calls = allCalls().filter(call => namespace(call) === 'stock');
  const rows = [], orders = new Map();
  for (const agent of state.agents) {
    const providers = agent.providers?.filter(provider => provider.namespace === 'stock') || [];
    const instances = new Set([...providers.map(provider => provider.id),
      ...calls.filter(call => call.agent === agent.name).map(stockInstance)]);
    if (!instances.size && agent.tools.some(tool => tool === 'stock' || tool.startsWith('stock.'))) instances.add('default');
    for (const instance of instances) {
      const personal = calls.filter(call => call.agent === agent.name && stockInstance(call) === instance &&
        call.status === 'success');
      const cash = personal.find(call => call.tool === 'stock.cash' && call.result?.balance !== undefined);
      const positions = personal.find(call => call.tool === 'stock.positions' && Array.isArray(call.result));
      const row = node('tr');
      row.append(node('td', '', title(agent.name) + ' / ' + instance),
        snapshotCell(cash, cash ? [cash.result.balance, cash.result.available, cash.result.reserved].map(number).join(' / ') +
          ' ' + (cash.result.currency || '') : ''),
        snapshotCell(positions, positions ? positions.result.map(item =>
          item.symbol + ' ' + number(item.quantity) + ' / ' + number(item.reserved)).join(', ') || 'No holdings' : ''));
      rows.push(row);
      for (const call of personal.slice().reverse()) {
        let values = [];
        if (call.tool === 'stock.orders' && Array.isArray(call.result)) values = call.result;
        if (['stock.place_order', 'stock.cancel_order', 'stock.buy_from_system'].includes(call.tool)) {
          values = [{client_order_id: call.arguments?.client_order_id, ...call.result}];
        }
        for (const order of values) {
          if (!order.client_order_id) continue;
          const key = agent.name + ':' + instance + ':' + order.client_order_id;
          const previous = orders.get(key)?.order;
          const status = call.tool === 'stock.buy_from_system' ? 'PURCHASED' : order.status;
          orders.set(key, {call, instance, order: {...previous, ...order, status}});
        }
      }
    }
  }
  $('stock-accounts').replaceChildren(...rows);
  if (!rows.length) {
    const row = node('tr'), cell = node('td', 'business-empty', 'No stock tools configured.');
    cell.colSpan = 3;
    row.append(cell);
    $('stock-accounts').append(row);
  }
  const recent = [...orders.values()].sort((a, b) => Date.parse(b.call.timestamp) - Date.parse(a.call.timestamp)).slice(0, 15);
  feed('stock-orders', recent.map(({call, instance, order}) => activityRow(call,
    `${order.symbol || 'Order'} · ${order.side || (call.tool === 'stock.buy_from_system' ? 'BUY' : 'Side not recorded')} · ${order.status || 'Status not recorded'}`,
    `${instance} · ${number(order.quantity)} shares · Price ${number(order.limit_price ?? order.unit_price)} · ` +
    `Filled ${number(order.filled_quantity)} · ${order.client_order_id}`)),
    'No orders observed. A submitted order is not a completed trade; status comes from tool results.');
  const activity = calls.filter(call => !['stock.cash', 'stock.positions', 'stock.orders',
    'stock.place_order', 'stock.cancel_order', 'stock.buy_from_system'].includes(call.tool)).slice(0, 10);
  feed('stock-events', activity.map(call => activityRow(call, call.tool.replace('stock.', '').replaceAll('_', ' '), stockAction(call))),
    'Bank linking, deposits, registration and market observations will appear here.');
}
function renderBusinessPreview(call) {
  const panel = $('business-preview');
  panel.replaceChildren();
  if (call?.tool?.startsWith('chat.')) {
    for (const message of chatMessages(call)) {
      const article = node('article', 'mail-message');
      article.append(node('h3', '', 'Chat message'),
        node('div', 'mail-meta', 'From: ' + chatName(message.from) + ' · Conversation: ' +
          (message.topic || call.arguments?.topic || '') + (message.seq ? ' · Message #' + message.seq : '')),
        node('pre', 'mail-body', chatText(message.content)));
      panel.append(article);
    }
  }
  if (call?.tool?.startsWith('cloud.file_')) {
    const article = node('article', 'mail-message');
    article.append(node('h3', '', call.arguments?.path || call.result?.path || 'Cloud file'),
      node('div', 'mail-meta', cloudDescription(call)));
    const content = call.result?.content_base64 || call.arguments?.content_base64;
    if (call.tool === 'cloud.file_upload' && typeof call.arguments?.text === 'string') {
      const text = call.arguments.text;
      article.append(node('pre', 'mail-body', text.slice(0, 9216) + (text.length > 9216 ? '\n[Preview truncated]' : '')));
    } else if (content && /\.(txt|md|csv|json|log)$/i.test(call.arguments?.path || '')) {
      try {
        const bytes = Uint8Array.from(atob(content.slice(0, 12288)), character => character.charCodeAt(0));
        const text = new TextDecoder('utf-8', {fatal: true}).decode(bytes);
        article.append(node('pre', 'mail-body', text + (content.length > 12288 ? '\n[Preview truncated]' : '')));
      } catch {
        article.append(node('p', 'business-empty', 'This file has no UTF-8 text preview.'));
      }
    }
    panel.append(article);
  }
  panel.classList.toggle('hidden', !panel.childElementCount);
}

function renderCards() {
  $('agents').replaceChildren(...state.agents.map(agent=>{
    const card=node('button','agent'+(agent.name===selectedAgent?' selected':'')); card.type='button'; card.setAttribute('aria-pressed',String(agent.name===selectedAgent)); card.dataset.agent=agent.name;
    card.title='Person ID: '+agent.name;
    const top=node('div','agent-top'); top.append(node('span','avatar',title(agent.name)[0].toUpperCase()));
    const identity=node('div'); const asn=agent.service.match(/^hnode_(\d+)_/); identity.append(node('span','agent-name',title(agent.name)),node('span','agent-address',agent.address||(asn?'AS '+asn[1]:'Address pending'))); top.append(identity);
    const last = agent.calls.at(-1);
    const tool = node('div', 'latest-tool', last ? 'Last call · ' + last.tool : 'No calls yet');
    const footer = node('div', 'agent-footer');
    const count = node('span');
    count.append(node('b', '', String(agent.tool_count)), ' calls');
    footer.append(count, node('span', '', agent.cycle ? 'Moment ' + agent.cycle : 'Waiting to start'));
    card.append(top, badge(agent.status), tool, node('p', 'agent-task', agent.description), footer);
    card.addEventListener('click',()=>{selectedAgent=agent.name;selectedCall=null;$('agent-filter').value=agent.name;render();}); return card;
  }));
}
function renderCalls() {
  const calls = allCalls();
  $('call-count').textContent = calls.length + ' calls';
  const tools = [...new Set(calls.map(call => call.tool))].sort();
  if (tools.join(',') !== filterTools) {
    const filter = $('tool-filter');
    const previous = filter.value;
    filter.replaceChildren(new Option('All tools', ''), ...tools.map(tool => new Option(tool, tool)));
    filter.value = tools.includes(previous) ? previous : '';
    filterTools = tools.join(',');
  }
  const visible = calls.filter(call =>
    (!$('agent-filter').value || call.agent === $('agent-filter').value) &&
    (!$('service-filter').value || namespace(call) === $('service-filter').value) &&
    (!$('tool-filter').value || call.tool === $('tool-filter').value) &&
    (!$('errors-only').checked || call.status !== 'success')).slice(0, 150);
  $('empty-calls').classList.toggle('hidden', visible.length > 0);
  if (!visible.length) {
    $('empty-calls').querySelector('strong').textContent = calls.length ? 'No matching calls' : 'No tool calls yet';
  }
  $('calls').replaceChildren(...visible.map(call => {
    const row = node('tr', call.call_id === selectedCall ? 'selected' : '');
    row.tabIndex = 0;
    const status = node('td');
    status.append(badge(call.status));
    row.append(node('td', 'time', clock(call.timestamp)), node('td', '', title(call.agent)),
      node('td', 'mono', call.tool), status, node('td', 'number mono', duration(call)));
    row.addEventListener('click', () => {
      selectedCall = call.call_id;
      renderCalls();
    });
    row.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        row.click();
      }
    });
    return row;
  }));
  const chosen = visible.find(call => call.call_id === selectedCall);
  if (chosen) {
    const {arguments: parameters, result, ...detail} = chosen;
    $('call-arguments').textContent=JSON.stringify(parameters, null, 2);
    $('call-result').textContent=JSON.stringify(result, null, 2);
    $('call-detail').textContent=JSON.stringify(detail,null,2);
  } else {
    $('call-arguments').textContent='Select a call to inspect every business parameter.';
    $('call-result').textContent='Full observations appear here. Authentication secrets are hidden.';
    $('call-detail').textContent='Timing, source and errors appear here.';
  }
  renderMail(chosen);
  renderBusinessPreview(chosen);
}
function renderMail(call) {
  const panel = $('mail-preview');
  panel.replaceChildren();
  let messages = [];
  if (['email.send', 'email.reply', 'email.forward'].includes(call?.tool)) {
    messages = [{
      from: call.result.sender || title(call.agent),
      to: call.result.recipient || call.arguments.to || call.arguments.recipient,
      subject: call.result.subject || call.arguments.subject,
      body: call.arguments.body
    }];
  } else if (call?.tool === 'email.read' && call.status === 'success') {
    messages = [call.result];
  } else if (['email.inbox', 'email.sent', 'email.search', 'email.thread'].includes(call?.tool)) {
    messages = Array.isArray(call.result) ? call.result : call.result.messages || [];
  }
  panel.classList.toggle('hidden', !messages.length);
  for (const message of messages) {
    const article = node('article', 'mail-message');
    article.append(node('h3', '', message.subject || '(No subject)'));
    article.append(node('div', 'mail-meta', 'From: ' + (message.from || 'Unknown') + ' · To: ' + (message.to || title(call.agent))));
    if (message.inReplyTo) article.append(node('div', 'mail-meta', 'In reply to: ' + message.inReplyTo));
    article.append(node('pre', 'mail-body', message.body ?? message.preview ?? 'No message text recorded.'));
    panel.append(article);
  }
}
function renderDetails() {
  const agent=state.agents.find(agent=>agent.name===selectedAgent); if (!agent) return;
  $('detail-name').textContent=title(agent.name); const status=badge(agent.status); status.id='detail-status'; $('detail-status').replaceWith(status);
  const framework = {dsh:'DeepSeek Harness',langchain:'LangChain'}[agent.framework] || agent.framework;
  $('detail-meta').textContent = [
    framework, 'Person ' + agent.name, agent.address || 'Address not available',
    agent.run_id ? 'Run ' + agent.run_id.slice(0, 12) : 'No run recorded',
    agent.last_update ? 'Last event ' + clock(agent.last_update) : ''
  ].filter(Boolean).join(' · ');
  $('detail-background').textContent = agent.description || 'No resident background configured.';
  $('detail-rest').textContent = agent.rest_reason + (agent.wake_at ? ' · next wake ' + clock(agent.wake_at) : '');
  $('permission-count').textContent='('+agent.tools.length+')'; $('permissions').replaceChildren(...agent.tools.map(tool=>node('span','permission',tool)));
  $('reply').textContent=agent.reply ? typeof agent.reply==='string' ? agent.reply : JSON.stringify(agent.reply,null,2) : 'No reflection yet.';
  $('agent-error').classList.toggle('hidden',!agent.error); $('agent-error').textContent=agent.error||'';
  const events = agent.events.slice(-12).reverse();
  $('events').replaceChildren(...events.map(event => {
    const item = node('div', 'event');
    const kind = event.event;
    let label = kind.replaceAll('_', ' ');
    if (event.cycle) label += ' · moment ' + event.cycle;
    if (event.seconds !== undefined) label += ' · ' + event.seconds + ' s';
    if ((kind === 'device_notification' || kind === 'notification_failed') && event.source) {
      label += ' · ' + (event.instance || event.source);
      if (event.type) label += ' · ' + event.type.replaceAll('_', ' ');
    }
    item.append(node('div','event-label',label),node('div','event-time',clock(event.timestamp))); return item;
  }));
  if (!events.length) $('events').append(node('p','task','Execution events will appear here.'));
}
function renderNotifications() {
  const rows = [];
  for (const agent of state.agents) {
    // An operation already in progress when a notification arrived does not count.
    const calls = agent.calls.map(call => ({tool: call.tool, start: Date.parse(call.timestamp) - call.duration_ms}))
      .sort((a, b) => a.start - b.start);
    for (const [index, event] of agent.events.entries()) {
      if (!['device_notification', 'reminder_received', 'notification_failed'].includes(event.event)
          || event.source === 'device') continue;
      const failure = event.event === 'notification_failed';
      const source = systemNames[event.source] || event.source;
      const item = node('article', 'business-event');
      const heading = node('div', 'business-event-heading');
      heading.append(node('strong', '', title(agent.name) + ' · ' + source),
        node('small', 'business-meta', clock(event.timestamp)));
      item.append(heading, node('p', failure ? 'business-error' : 'business-text',
        event.text || event.error || (event.type || event.event).replaceAll('_', ' ')));
      if (!failure) {
        // Multiple notifications can arrive in one turn. Report temporal order only.
        const subsequent = agent.events.slice(index + 1);
        const wake = subsequent.find(e => e.event === 'waking');
        const call = calls.find(c => c.start >= Date.parse(event.timestamp));
        const details = [(event.type || 'reminder').replaceAll('_', ' ')];
        if (wake) details.push('Next turn ' + clock(wake.timestamp));
        if (call) details.push('Next tool ' + call.tool + ' · ' + clock(call.start));
        item.append(node('small', 'business-meta', details.join(' · ')));
      }
      rows.push({item, time: event.timestamp || ''});
    }
  }
  $('notification-count').textContent = rows.length + ' events';
  feed('notifications', rows.sort((a, b) => b.time.localeCompare(a.time)).map(row => row.item),
    'No device notifications in the current log window.');
}

function renderSales() {
  const unique=new Map();
  for(const agent of state.agents){
    for(const sale of agent.sales){
      const key=sale.checkout||`${sale.shop||'shop'}:${sale.id}`;
      const previous=unique.get(key);
      unique.set(key,{...previous,...sale,agent:agent.name,sellers:sale.sellers?.length?sale.sellers:previous?.sellers||[]});
    }
  }
  const sales=[...unique.values()].sort((a,b)=>(b.observed_at||'').localeCompare(a.observed_at||'')||Number(b.id)-Number(a.id));
  $('sale-count').textContent=sales.length+' sales';
  $('sales').replaceChildren(...sales.map(sale=>{
    const row=node('div','sale-row');
    const buyer=title(sale.agent)||sale.buyer;
    const sellers=sale.sellers.length?sale.sellers.join(', '):'Marketplace';
    row.append(node('strong','',sale.title),node('span','',buyer+' → '+sellers),node('span','mono',(sale.amountMinor/100).toFixed(2)+' '+sale.currency),node('span','mono','Order #' + sale.id));
    return row;
  }));
  if(!sales.length)$('sales').append(node('p','sales-empty','No verified sales yet. Residents decide whether to buy; only confirmed paid orders appear here.'));
}
function render() {
  if (!state.agents.some(agent=>agent.name===selectedAgent)) selectedAgent=state.agents[0]?.name;
  $('nav-count').textContent=String(state.agents.length);
  $('stat-working').textContent=state.agents.filter(a=>a.status === 'running').length;
  $('stat-waiting').textContent=state.agents.filter(a=>['starting','resting','recovering','container_paused'].includes(a.status)).length;
  $('stat-completed').textContent=state.agents.filter(a=>['completed','failed','stopped','not_started'].includes(a.status)).length;
  $('stat-failures').textContent=state.agents.reduce((sum,a)=>sum+a.failure_count,0);
  const names=state.agents.map(a=>a.name+':'+a.display_name).join(','); if(names!==filterNames){const old=$('agent-filter').value;$('agent-filter').replaceChildren(new Option('All agents',''),...state.agents.map(a=>new Option(title(a.name),a.name)));$('agent-filter').value=old;filterNames=names;}
  const fresh=state.updated&&Date.now()-Date.parse(state.updated)<20000&&!state.error;
  $('connection').textContent=state.error?'Observation unavailable':fresh?'Live observation':state.updated?'Observation delayed':'Connecting';
  $('live-indicator').className='live-indicator '+(fresh?'live':state.error?'offline':'');
  $('updated').textContent=state.updated?'Updated '+clock(state.updated):'Waiting for an observation';
  $('error-banner').classList.toggle('hidden',!state.error);$('error-banner').textContent=state.error||'';
  renderCards();renderSystems();renderCalls();renderDetails();renderNotifications();renderSales();renderChat();renderCloud();renderStock();
  renderResources();
}
$('resource-sort').addEventListener('change', renderResources);
for(const id of ['agent-filter','service-filter','tool-filter','errors-only'])$(id).addEventListener('change',()=>{selectedCall=null;renderSystems();renderCalls();});
async function refresh() {
  try { const response=await fetch('/api/state',{signal:AbortSignal.timeout(12000)});if(!response.ok)throw new Error('Dashboard returned HTTP '+response.status);state=await response.json();render(); }
  catch(error) { $('connection').textContent='Dashboard disconnected';$('live-indicator').className='live-indicator offline';$('error-banner').textContent=String(error);$('error-banner').classList.remove('hidden'); }
  finally { setTimeout(refresh,2000); }
}
refresh();
