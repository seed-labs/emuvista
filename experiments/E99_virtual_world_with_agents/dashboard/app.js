const $ = id => document.getElementById(id);
const labels = {running:'Thinking or acting',calling_tool:'Calling tool',waiting:'Waiting for services',starting:'Starting',paused:'Between rounds',resting:'Resting',recovering:'Retrying later',container_paused:'Container paused',completed:'Stopped normally',failed:'Failed',stopped:'Stopped',not_started:'Not started',unavailable:'Unavailable',unknown:'Unknown',suspended:'Paused',success:'Success',error:'Error',denied:'Denied',interrupted:'Interrupted'};
let state = {agents:[]}, selectedAgent = null, selectedCall = null, filterNames = '', filterTools = '';
function node(tag, cls, text) { const el = document.createElement(tag); if (cls) el.className = cls; if (text !== undefined) el.textContent = text; return el; }
function title(identity) { return state.agents.find(agent=>agent.name===identity)?.display_name || identity || '—'; }
function badge(status, call=false) { return node('span','status '+status,call&&status==='running'?'Running':labels[status]||status); }
function clock(value) { if (!value) return 'Not recorded'; const date = new Date(value); return Number.isNaN(date.getTime()) ? 'Not recorded' : date.toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}); }
function duration(call) { if (call.duration_ms !== undefined && call.duration_ms !== null) return call.duration_ms < 1000 ? call.duration_ms+' ms' : (call.duration_ms/1000).toFixed(1)+' s'; if (call.status==='running' && call.timestamp) return Math.max(0,(Date.now()-Date.parse(call.timestamp))/1000).toFixed(1)+' s'; return '—'; }
function allCalls() { return state.agents.flatMap(agent => agent.calls.map((call,index)=>({...call,agent:agent.name,key:agent.name+':'+(agent.run_id||'legacy')+':'+call.id,order:index}))).sort((a,b)=> a.timestamp && b.timestamp ? b.timestamp.localeCompare(a.timestamp) : a.timestamp ? -1 : b.timestamp ? 1 : b.order-a.order); }
const systemNames = {
  email: 'Email', payment: 'Payment', bank: 'Banking', shop: 'Marketplace',
  cloud: 'Cloud drive', chat: 'Chat', stock: 'Stocks', social: 'Social network',
  world: 'World discovery', network: 'Network', life: 'Life'
};
const failedStatuses = new Set(['error', 'denied', 'interrupted']);
function namespace(call) { return (call.tool || '').split('.')[0]; }
function observedAt(call) { return call.finished_at || call.timestamp; }
function observedCalls() {
  return allCalls().sort((a, b) => (observedAt(b) || '').localeCompare(observedAt(a) || ''));
}
function number(value) {
  return value === undefined || value === null || value === '' || !Number.isFinite(Number(value)) ?
    'Not observed' : Number(value).toLocaleString([], {maximumFractionDigits: 8});
}
function openCall(call) {
  selectedCall = call.key;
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
  top.append(node('strong', '', heading), badge(call.status, true));
  row.append(top, node('small', 'business-meta',
    title(call.agent) + ' · ' + call.tool + ' · ' + clock(observedAt(call))));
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
  for (const name of ['shop', 'chat', 'cloud', 'stock', 'social']) {
    $(name + '-panel').classList.toggle('hidden', !configured.has(name));
  }
  $('business-panels').classList.toggle('hidden', !configured.has('chat') && !configured.has('cloud'));
  const applications = ['email', 'payment', 'bank', 'shop', 'cloud', 'chat', 'stock', 'social'];
  const namespaces = [...new Set([...configured, ...calls.map(namespace)])].sort();
  const previous = $('service-filter').value;
  $('service-filter').replaceChildren(new Option('All systems', ''),
    ...namespaces.map(name => new Option(systemNames[name] || name, name)));
  $('service-filter').value = namespaces.includes(previous) ? previous : '';
  $('systems').replaceChildren(...applications.filter(name => configured.has(name)).map(name => {
    const matching = calls.filter(call => namespace(call) === name);
    const active = matching.filter(call => call.status === 'running').length;
    const errors = matching.filter(call => failedStatuses.has(call.status)).length;
    const card = node('button', 'system-card' + (previous === name ? ' selected' : ''));
    card.type = 'button';
    card.setAttribute('aria-pressed', String(previous === name));
    card.append(node('strong', '', systemNames[name]), node('span', 'system-count', String(matching.length)),
      node('small', '', `${active} active · ${errors} failures`),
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
  const registration = observedCalls().find(call => call.tool === 'chat.register' &&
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
  const calls = observedCalls().filter(call => ['chat.send', 'chat.read'].includes(call.tool)).slice(0, 12);
  feed('chat-activity', calls.map(call => {
    const heading = call.tool === 'chat.send' ? 'Message to ' + chatName(call.arguments?.recipient) :
      'Read conversation ' + (call.arguments?.topic || '');
    const contents = call.status === 'success' || call.status === 'running' ?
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
  const calls = observedCalls().filter(call => actions[call.tool]).slice(0, 12);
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
    const link = node('button', 'observation-link', 'Observed ' + clock(observedAt(call)));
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
  const calls = observedCalls().filter(call => namespace(call) === 'stock');
  const rows = [], orders = new Map();
  for (const agent of state.agents) {
    const providers = agent.providers?.filter(provider => provider.namespace === 'stock') || [];
    const instances = new Set([...providers.map(provider => provider.id),
      ...calls.filter(call => call.agent === agent.name).map(stockInstance)]);
    if (!instances.size && agent.tools.some(tool => tool === 'stock' || tool.startsWith('stock.'))) instances.add('default');
    for (const instance of instances) {
      const personal = calls.filter(call => call.agent === agent.name && stockInstance(call) === instance &&
        call.status === 'success' && call.result_source === 'event');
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
  const recent = [...orders.values()].sort((a, b) => (observedAt(b.call) || '').localeCompare(observedAt(a.call) || '')).slice(0, 15);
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
const socialFeeds = {for_you: 'For You', following: 'Following'};
const socialVisibility = {unlisted: 'unlisted', private: 'followers only', direct: 'mentioned people only'};
function plural(count, word) {
  return count + ' ' + (count === 1 ? word : word === 'reply' ? 'replies' : word + 's');
}
function socialLine(post) {
  const text = post.text || '';
  return post.author + ': ' + (text.length > 160 ? text.slice(0, 160) + '…' : text);
}
function socialPosts(calls) {
  // Post ids with their latest observed author and text, from any social result.
  const posts = new Map();
  const remember = post => { if (post && typeof post === 'object' && post.id && post.author) posts.set(post.id, post); };
  for (const call of calls.slice().reverse()) {
    const result = call.result || {};
    for (const key of ['posts', 'recent_posts', 'earlier', 'replies']) {
      if (Array.isArray(result[key])) result[key].forEach(remember);
    }
    remember(result.post);
    if (call.tool === 'social.post') remember(result);
    if (Array.isArray(result.notifications)) result.notifications.forEach(item => remember(item.post));
  }
  return posts;
}
function socialPostRow(call, posts) {
  const args = call.arguments || {}, result = call.result || {};
  if (call.tool === 'social.delete') {
    const post = posts.get(args.id);
    return activityRow(call, 'Deleted a post', post ? post.text : 'Post ' + (args.id || ''));
  }
  const parent = args.reply_to && posts.get(args.reply_to);
  const heading = args.reply_to ? 'Reply to ' + (parent?.author || 'post ' + args.reply_to) : 'New post';
  const visibility = socialVisibility[result.visibility || args.visibility];
  const lines = [call.status === 'success' && result.text !== undefined ? result.text : args.text || ''];
  if (parent) lines.push('↳ ' + socialLine(parent));
  if (call.status === 'success' && result.id) lines.push('Post ' + result.id + (visibility ? ' · ' + visibility : ''));
  return activityRow(call, heading, lines.filter(Boolean).join('\n'));
}
function socialActivityRow(call, posts) {
  const args = call.arguments || {}, result = call.result || {};
  const action = call.tool.replace('social.', '');
  const target = posts.get(args.id);
  const ok = call.status === 'success';
  const listing = items => (Array.isArray(items) ? items : []).slice(0, 3).map(socialLine).join('\n');
  if (action === 'timeline' || action === 'hashtag') {
    const name = action === 'hashtag' ? '#' + String(args.tag || result.hashtag || '').replace(/^#/, '') :
      (socialFeeds[args.feed || result.feed || 'for_you'] || args.feed) + ' feed';
    const count = ok && Array.isArray(result.posts) ? ' · ' + plural(result.posts.length, 'post') : '';
    const more = args.page ? ' · next page' : '';
    return activityRow(call, 'Read ' + name + count + more, ok ? listing(result.posts) || 'No posts in this feed yet.' : '');
  }
  if (['like', 'unlike', 'boost', 'unboost', 'open'].includes(action)) {
    const verb = {like: 'Liked', unlike: 'Removed like from', boost: 'Boosted', unboost: 'Undid boost of', open: 'Opened'}[action];
    const post = ok && action === 'open' ? result.post : target;
    const replies = ok && action === 'open' && Array.isArray(result.replies) ? '\n' + plural(result.replies.length, 'reply') + ' shown' : '';
    return activityRow(call, verb + ' ' + (post ? post.author + "'s post" : 'post ' + (args.id || '')),
      post ? post.text + replies : '');
  }
  if (action === 'follow' || action === 'unfollow') {
    const pending = ok && result.requested ? 'Follow request pending' : '';
    return activityRow(call, (action === 'follow' ? 'Followed ' : 'Unfollowed ') + (result.account || args.account || ''), pending);
  }
  if (action === 'profile') {
    const name = args.account ? (result.account || args.account) + "'s profile" : 'own profile';
    const counts = ok ? [result.bio, number(result.followers) + ' followers · ' + number(result.following) + ' following' +
      (result.you_follow ? ' · you follow' : '') + (result.follows_you ? ' · follows you' : '')] : [];
    return activityRow(call, 'Viewed ' + name, counts.filter(Boolean).join('\n'));
  }
  if (action === 'edit_profile') {
    return activityRow(call, 'Edited profile', [args.name, args.bio].filter(value => typeof value === 'string').join('\n'));
  }
  if (action === 'notifications') {
    const items = ok && Array.isArray(result.notifications) ? result.notifications : [];
    return activityRow(call, 'Read notifications' + (ok ? ' · ' + items.length : ''),
      items.slice(0, 4).map(item => String(item.type || 'notification').replaceAll('_', ' ') + (item.from ? ' from ' + item.from : '')).join('\n'));
  }
  if (action === 'search') {
    const found = ok ? [...(result.people || []).map(person => person.account), ...(result.hashtags || []).map(tag => tag.tag)] : [];
    return activityRow(call, 'Searched "' + (args.query || '') + '"', found.join(' · ') || (ok ? 'Nothing found.' : ''));
  }
  return activityRow(call, action.replaceAll('_', ' '), '');
}
function renderSocial() {
  const calls = observedCalls().filter(call => namespace(call) === 'social');
  const posts = socialPosts(calls);
  const writes = new Set(['social.post', 'social.delete']);
  feed('social-posts', calls.filter(call => writes.has(call.tool)).slice(0, 15).map(call => socialPostRow(call, posts)),
    'No posts yet. Posts and replies appear after residents publish them.');
  feed('social-activity', calls.filter(call => !writes.has(call.tool)).slice(0, 15).map(call => socialActivityRow(call, posts)),
    'Feeds read, likes, boosts, follows and profile views appear here.');
}
function socialPreviewPosts(call) {
  const result = call.result || {};
  if (call.status !== 'success') return [];
  const list = call.tool === 'social.post' ? [result] : [];
  if (result.post) list.push(...(result.earlier || []), result.post, ...(Array.isArray(result.replies) ? result.replies : []));
  for (const key of ['posts', 'recent_posts']) if (Array.isArray(result[key])) list.push(...result[key]);
  if (Array.isArray(result.notifications)) list.push(...result.notifications.map(item => item.post).filter(Boolean));
  return list.filter(post => post && post.author);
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
  if (call?.tool?.startsWith('social.')) {
    for (const post of socialPreviewPosts(call)) {
      const article = node('article', 'mail-message');
      const posted = Date.parse(post.posted);
      const facts = ['Post ' + post.id, Number.isNaN(posted) ? '' : new Date(posted).toLocaleString(),
        post.boosted_by ? 'boosted by ' + post.boosted_by : '', post.reply_to ? 'reply to post ' + post.reply_to : '',
        socialVisibility[post.visibility] || '', [plural(post.replies, 'reply'), plural(post.boosts, 'boost'), plural(post.likes, 'like')].join(' · '),
        [post.liked ? 'liked' : '', post.boosted ? 'boosted' : ''].filter(Boolean).join(' and ')];
      article.append(node('h3', '', post.author + ' · ' + (post.name || '')),
        node('div', 'mail-meta', facts.filter(Boolean).join(' · ')));
      if (post.content_warning) article.append(node('div', 'mail-meta', 'Content warning: ' + post.content_warning));
      article.append(node('pre', 'mail-body', post.text || ''));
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
    const tool=node('div','current-tool',agent.active_tools.length ? agent.active_tools.map(call=>call.tool).join(' · ') : 'No active tool');
    if (!agent.active_tools.length && agent.calls.length) tool.title='Latest: '+agent.calls[agent.calls.length-1].tool;
    const footer=node('div','agent-footer'); const count=node('span'); count.append(node('b','',String(agent.tool_count)),' calls'); footer.append(count,node('span','',agent.cycle ? 'Moment '+agent.cycle : agent.round ? 'Round '+agent.round : 'Awaiting life'));
    card.append(top,badge(agent.status),tool,node('p','agent-task',agent.intention||agent.description||agent.task),footer);
    card.addEventListener('click',()=>{selectedAgent=agent.name;selectedCall=null;$('agent-filter').value=agent.name;render();}); return card;
  }));
}
function renderCalls() {
  const calls=allCalls(); $('call-count').textContent=calls.length+' calls';
  const tools=[...new Set(calls.map(call=>call.tool))].sort();
  if(tools.join(',')!==filterTools){const old=$('tool-filter').value;$('tool-filter').replaceChildren(new Option('All tools',''),...tools.map(tool=>new Option(tool,tool)));$('tool-filter').value=old;filterTools=tools.join(',');}
  const visible=calls.filter(call=>(!$('agent-filter').value||call.agent===$('agent-filter').value)&&(!$('service-filter').value||namespace(call)===$('service-filter').value)&&(!$('tool-filter').value||call.tool===$('tool-filter').value)&&(!$('errors-only').checked||['error','denied','interrupted'].includes(call.status))).slice(0,150);
  $('empty-calls').classList.toggle('hidden',visible.length>0);
  if (!visible.length) { $('empty-calls').querySelector('strong').textContent=calls.length ? 'No matching calls' : 'No tool calls yet'; }
  $('calls').replaceChildren(...visible.map(call=>{
    const row=node('tr',call.key===selectedCall?'selected':''); row.tabIndex=0;
    row.append(node('td','time',clock(call.timestamp)),node('td','',title(call.agent)),node('td','mono',call.tool),node('td',''),node('td','number mono',duration(call))); row.children[3].append(badge(call.status,true));
    const choose=()=>{selectedCall=call.key;renderCalls();}; row.addEventListener('click',choose);row.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();choose();}}); return row;
  }));
  const chosen=calls.find(call=>call.key===selectedCall);
  if (chosen) {
    const {key,order,arguments:parameters,result,...detail}=chosen;
    $('call-arguments').textContent=JSON.stringify(parameters??{},null,2);
    $('call-result').textContent=result===undefined ? 'No result recorded yet.' : JSON.stringify(result,null,2);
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
  const panel=$('mail-preview');panel.replaceChildren();
  let messages=[];
  if(call?.tool==='email.send')messages=[{from:call.result?.sender||title(call.agent),to:call.arguments?.recipient,subject:call.arguments?.subject,body:call.arguments?.body}];
  if(call?.tool==='email.inbox'&&Array.isArray(call.result))messages=call.result;
  panel.classList.toggle('hidden',!messages.length);
  for(const message of messages){
    const article=node('article','mail-message');article.append(node('h3','',message.subject||'(No subject)'));
    article.append(node('div','mail-meta','From: '+(message.from||'Unknown')+' · To: '+(message.to||title(call.agent))));
    if(message.inReplyTo)article.append(node('div','mail-meta','In reply to: '+message.inReplyTo));
    const hidden=message.body===undefined||message.body==='[redacted]';
    article.append(node('pre','mail-body',hidden?'This event did not record a mail body.':String(message.body)));
    panel.append(article);
  }
}
function renderDetails() {
  const agent=state.agents.find(agent=>agent.name===selectedAgent); if (!agent) return;
  $('detail-name').textContent=title(agent.name); const status=badge(agent.status); status.id='detail-status'; $('detail-status').replaceWith(status);
  const framework = {dsh:'DeepSeek Harness',langchain:'LangChain'}[agent.framework] || agent.framework;
  $('detail-meta').textContent=[framework, 'Person '+agent.name,agent.address||'Address not available',agent.run_id?'Run '+agent.run_id.slice(0,12):agent.events.length?'Legacy logs':'No run recorded',agent.last_update?'Last event '+clock(agent.last_update):'No timestamped event'].filter(Boolean).join(' · ');
  $('detail-background').textContent=agent.description||agent.task||'No resident background configured.';
  $('detail-intention').textContent=agent.intention||'Intentions are retained in the framework conversation.';
  $('detail-rest').textContent=agent.wake_at ? (agent.rest_reason||'Resting')+' · next wake '+clock(agent.wake_at) : agent.mode==='resident' ? 'Chooses what to do and when to return.' : 'Earlier task-based image.';
  $('permission-count').textContent='('+agent.tools.length+')'; $('permissions').replaceChildren(...agent.tools.map(tool=>node('span','permission',tool)));
  $('reply').textContent=agent.reply ? typeof agent.reply==='string' ? agent.reply : JSON.stringify(agent.reply,null,2) : 'No reflection yet.';
  $('agent-error').classList.toggle('hidden',!agent.error); $('agent-error').textContent=agent.error||'';
  const events=agent.events.filter(event=>!['tool_started','tool_finished','tool_failed','tool'].includes(event.event)).slice(-12).reverse();
  $('events').replaceChildren(...events.map(event=>{
    const item=node('div','event'); const kind=event.event||event.status||(event.error?'error':'message');
    let label=kind.replaceAll('_',' '); if(event.cycle)label+=' · moment '+event.cycle; else if(event.round)label+=' · round '+event.round; if(event.services?.length)label+=' · '+event.services.join(', '); if(event.seconds!==undefined)label+=' · '+event.seconds+' s';
    if ((kind === 'device_notification' || kind === 'notification_failed') && event.source) {
      label += ' · ' + (event.instance || event.source);
      if (event.type) label += ' · ' + event.type.replaceAll('_', ' ');
    }
    item.append(node('div','event-label',label),node('div','event-time',clock(event.timestamp))); return item;
  }));
  if (!events.length) $('events').append(node('p','task','Execution events will appear here.'));
}
function renderSales() {
  const unique=new Map();
  for(const agent of state.agents){
    for(const sale of agent.sales||[]){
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
    row.append(node('strong','',sale.title||sale.product),node('span','',buyer+' → '+sellers),node('span','mono',(sale.amountMinor/100).toFixed(2)+' '+sale.currency),node('span','mono','Order #' + sale.id));
    return row;
  }));
  if(!sales.length)$('sales').append(node('p','sales-empty','No verified sales yet. Residents decide whether to buy; only confirmed paid orders appear here.'));
}
function render() {
  if (!state.agents.some(agent=>agent.name===selectedAgent)) selectedAgent=state.agents[0]?.name;
  $('nav-count').textContent=String(state.agents.length);
  $('stat-working').textContent=state.agents.filter(a=>['running','calling_tool'].includes(a.status)).length;
  $('stat-waiting').textContent=state.agents.filter(a=>['starting','waiting','paused','resting','recovering'].includes(a.status)).length;
  $('stat-completed').textContent=state.agents.filter(a=>['completed','failed','stopped','not_started'].includes(a.status)).length;
  $('stat-failures').textContent=state.agents.reduce((sum,a)=>sum+a.failure_count,0);
  const names=state.agents.map(a=>a.name+':'+a.display_name).join(','); if(names!==filterNames){const old=$('agent-filter').value;$('agent-filter').replaceChildren(new Option('All agents',''),...state.agents.map(a=>new Option(title(a.name),a.name)));$('agent-filter').value=old;filterNames=names;}
  const fresh=state.updated&&Date.now()-Date.parse(state.updated)<20000&&!state.error;
  $('connection').textContent=state.error?'Observation unavailable':fresh?'Live observation':state.updated?'Observation delayed':'Connecting';
  $('live-indicator').className='live-indicator '+(fresh?'live':state.error?'offline':'');
  $('updated').textContent=state.updated?'Updated '+clock(state.updated):'Waiting for an observation';
  $('error-banner').classList.toggle('hidden',!state.error);$('error-banner').textContent=state.error||'';
  $('legacy-banner').classList.toggle('hidden',!state.agents.some(a=>a.events.length&&!a.detailed_events));
  renderCards();renderSystems();renderCalls();renderDetails();renderSales();renderChat();renderCloud();renderStock();renderSocial();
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
