const $ = id => document.getElementById(id);
const labels = {
  updated: 'Updated', deciding: 'Deciding', ready: 'Ready to act', decision_failed: 'Decision failed', act: 'Act', wait: 'Wait',
  running: 'Thinking or acting', starting: 'Starting', resting: 'Resting', recovering: 'Retrying later',
  container_paused: 'Container paused', completed: 'Stopped normally', failed: 'Failed', stopped: 'Stopped',
  not_started: 'Not started', unavailable: 'Unavailable', success: 'Success', error: 'Error', denied: 'Denied', unknown: 'Unverified', pending: 'Waiting'
};
let state = {agents:[]}, selectedAgent = null, selectedCall = null, filterNames = '', filterTools = '';
function node(tag, cls, text) { const el = document.createElement(tag); if (cls) el.className = cls; if (text !== undefined) el.textContent = text; return el; }
function title(identity) { return state.agents.find(agent=>agent.name===identity)?.display_name || identity || '—'; }
function badge(status) { return node('span', 'status ' + status, labels[status]); }
function clock(value) { if (!value) return 'Not recorded'; const date = new Date(value); return Number.isNaN(date.getTime()) ? 'Not recorded' : date.toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}); }
function duration(call) {
  if (call.duration_ms == null) return call.batch_duration_ms == null ? '—' :
    duration({duration_ms: call.batch_duration_ms}) + ' shared';
  return call.duration_ms < 1000 ? call.duration_ms + ' ms' : (call.duration_ms / 1000).toFixed(1) + ' s';
}
function allCalls() {
  return state.agents.flatMap(agent => agent.calls).sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp));
}
const systemNames = {
  email: 'Email', payment: 'Payment', bank: 'Banking', shop: 'Marketplace',
  cloud: 'Cloud drive', chat: 'Chat', stock: 'Stocks', social: 'Social network',
  game: 'Physical world', file: 'Local files', bash: 'Shell', world: 'World discovery', network: 'Network', life: 'Life'
};
function namespace(call) { return call.tool.split('.')[0]; }
function matchesSystem(op, name) {
  return !name || namespace(op) === name ||
    (op.tool === 'game.buy' && (name === 'payment' || name === 'shop')) ||
    (op.tool === 'shop.pay' && name === 'payment');
}
function operations(call) { return call.operations || [call]; }
function toolLabel(call) {
  if (call.tool === 'skill' && call.arguments?.name) return 'Load Skill · ' + call.arguments.name;
  const names = operations(call).map(op => op.tool);
  if (names.length > 1 && names.every(name => name === names[0])) return names[0] + ' × ' + names.length;
  return names.join(' → ');
}
function failed(call) { return ['error', 'denied'].includes(call.status); }
function number(value) {
  return value === undefined || value === null || value === '' || !Number.isFinite(Number(value)) ?
    'Not observed' : Number(value).toLocaleString([], {maximumFractionDigits: 8});
}
function openCall(call) {
  selectedCall = call.call_id;
  $('agent-filter').value = call.agent;
  $('service-filter').value = namespace(operations(call)[0]);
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
function renderSystems(sales = paidOrders()) {
  const calls = allCalls();
  const configured = new Set(state.agents.flatMap(agent => agent.tools.map(tool => tool.split('.')[0])));
  for (const name of ['chat', 'cloud', 'stock', 'social']) {
    $(name + '-panel').classList.toggle('hidden', !configured.has(name));
  }
  $('business-panels').classList.toggle('hidden', !configured.has('chat') && !configured.has('cloud'));
  const applications = new Map(['email', 'payment', 'bank', 'shop', 'cloud', 'chat', 'stock', 'social', 'game']
    .map(name => [name, systemNames[name]]));
  for (const agent of state.agents) {
    for (const provider of agent.providers) {
      if (agent.tools.includes(provider.id) && provider.namespace === 'bank') {
        applications.set(provider.id, provider.name);
      }
    }
  }
  const namespaces = [...new Set([...configured, ...calls.flatMap(operations).map(namespace)])].sort();
  const previous = $('service-filter').value;
  $('service-filter').replaceChildren(new Option('All systems', ''),
    ...namespaces.map(name => new Option(applications.get(name) || systemNames[name] || name, name)));
  $('service-filter').value = namespaces.includes(previous) ? previous : '';
  $('systems').replaceChildren(...[...applications.keys()].filter(name => configured.has(name)).map(name => {
    const matching = calls.filter(call => operations(call).some(op => matchesSystem(op, name)));
    const errors = matching.filter(call => !call.operations && failed(call)).length;
    const unknown = matching.filter(call => call.operations || call.status === 'unknown').length;
    const card = node('button', 'system-card' + (previous === name ? ' selected' : ''));
    card.type = 'button';
    card.setAttribute('aria-pressed', String(previous === name));
    card.append(node('strong', '', applications.get(name)));
    const commerce = name === 'payment' || name === 'shop';
    if (commerce && sales.length) {
      card.append(node('span', 'system-count', String(sales.length)), node('small', '', 'Paid orders · View receipts ↓'),
        node('small', '', matching.length + ' related tool calls'));
    } else {
      card.append(node('span', 'system-count', String(matching.length)),
        node('small', '', `${matching.length - errors - unknown} successful · ${errors} failed` + (unknown ? ` · ${unknown} unverified` : '')),
        node('small', '', matching.length ? 'Recorded calls' : 'Tools available; no calls yet'));
    }
    card.addEventListener('click', () => {
      $('service-filter').value = $('service-filter').value === name ? '' : name;
      $('tool-filter').value = '';
      selectedCall = null;
      renderSystems();
      renderCalls();
      if (commerce && sales.length && $('service-filter').value === name) {
        $('shop-panel').scrollIntoView({behavior: 'smooth', block: 'nearest'});
      }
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
function chatName(contact) {
  if (!contact) return '';
  const display = contact.remark && contact.remark !== contact.name ?
    `${contact.remark} (${contact.name})` : contact.name;
  return `${display} · @${contact.username}`;
}
function chatMessages(call) {
  if (call.status !== 'success') return [];
  if (call.tool === 'chat.send') {
    return [{sender: title(call.agent), text: call.result.text, time: call.result.time || call.timestamp}];
  }
  return call.tool === 'chat.read' && Array.isArray(call.result?.messages) ? call.result.messages : [];
}
function renderChat() {
  const actions = {
    'chat.send': 'Send message', 'chat.read': 'Read messages', 'chat.add_friend': 'Send friend request',
    'chat.accept_friend': 'Accept friend request', 'chat.reject_friend': 'Decline friend request',
    'chat.remark': 'Set remark', 'chat.remove_friend': 'Remove friend'
  };
  const calls = allCalls().filter(call => actions[call.tool]).slice(0, 12);
  feed('chat-activity', calls.map(call => {
    const heading = [actions[call.tool], chatName(call.result?.contact)].filter(Boolean).join(' · ');
    const messages = chatMessages(call).slice(-3).map(message => message.sender + ': ' + message.text);
    return activityRow(call, heading, messages.join('\n') || call.result?.hint || call.result?.status?.replaceAll('_', ' '));
  }), 'Messages, friend requests and contact changes will appear here.');
}
function cloudHeading(call) {
  const actions = {
    login: 'Sign in', logout: 'Sign out',
    drives: 'List drives', files: 'Browse', search: 'Search files', mkdir: 'Create folder',
    rename: 'Rename', move: 'Move', copy: 'Copy', delete: 'Delete', read: 'Read',
    upload: 'Upload', download: 'Download', find: 'Find people', share: 'Share',
    shared_with_me: 'Incoming shares', shared_by_me: 'Outgoing shares',
    unshare: 'Stop sharing', permissions: 'Change permissions'
  };
  const action = call.tool.slice('cloud.'.length);
  const args = call.arguments || {}, result = call.result || {};
  const source = args.query || args.path || result.path;
  let target;
  if (['upload', 'move', 'copy', 'rename'].includes(action)) target = result.path || args.to || args.name;
  if (action === 'download') target = result.localPath || args.to;
  const subject = target && source && target !== source ? source + ' → ' + target : source;
  return [actions[action] || action.replaceAll('_', ' '), subject].filter(Boolean).join(' · ');
}
function cloudDescription(call) {
  const args = call.arguments || {}, result = call.result || {};
  const parts = [result.instance || args.instance];
  if (['cloud.login', 'cloud.logout'].includes(call.tool) && result.username) parts.push('@' + result.username);
  if (['cloud.share', 'cloud.unshare', 'cloud.permissions'].includes(call.tool)) {
    const recipient = result.recipient || args.to;
    if (recipient) parts.push('@' + recipient);
    parts.push(result.permission || args.permission);
  }
  if (result.bytes != null) parts.push(memoryUsage(result.bytes));
  if (result.total != null) parts.push(number(result.total) + (result.total === 1 ? ' result' : ' results'));
  parts.push(result.hint);
  return parts.filter(Boolean).join(' · ');
}
function renderCloud() {
  const calls = allCalls().filter(call => namespace(call) === 'cloud').slice(0, 12);
  feed('cloud-activity', calls.map(call => activityRow(call, cloudHeading(call), cloudDescription(call))),
    'Account activity, file operations and sharing will appear here.');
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
function stockOrders(call) {
  if (call.status !== 'success') return [];
  const result = call.result;
  if (call.tool === 'stock.orders') return Array.isArray(result) ? result : result?.items ?? [];
  if (!result?.symbol || !result.number || result.status === 'confirmation_required') return [];
  if (call.tool === 'stock.buy_from_system') {
    return [{...result, side: 'BUY', kind: 'SYSTEM', status: 'FILLED',
      filled_quantity: result.quantity, average_fill_price: result.unit_price}];
  }
  return result.side && result.status ? [result] : [];
}
function stockAction(call) {
  const args = call.arguments || {}, result = call.result || {};
  if (call.status !== 'success') return result.hint;
  if (result.virtual_quote) {
    const {symbol, currency, virtual_quote: market, quote} = result;
    return `${symbol} (${currency}) · Local bid / ask ${number(market.best_bid)} / ${number(market.best_ask)}` +
      ` · Last trade ${number(market.last_trade_price)} · External reference ${number(quote.last_trade_price)}` +
      ` (${quote.trade_status.replaceAll('_', ' ')})`;
  }
  if (Array.isArray(result) && ['stock.market', 'stock.search'].includes(call.tool)) {
    return result.map(item => item.symbol).join(', ') || 'No symbols';
  }
  if (result.watchlist) return Object.keys(result.watchlist).join(', ') || 'Empty watchlist';
  if (result.banks) return result.banks.join(', ') || result.hint;
  if (result.cards) return result.cards.map(card => card.bank + ' ••••' + card.last4).join(', ') || result.hint;
  if (result.signedIn !== undefined) return result.signedIn ? 'Signed in as ' + result.email : 'Signed out';
  if (['stock.funds', 'stock.transactions'].includes(call.tool)) {
    return (result.items ?? []).slice(0, 3).map(item => [item.number && '#' + item.number, item.symbol,
      item.side || item.kind.replaceAll('_', ' '), item.status, item.quantity && number(item.quantity) + ' shares',
      item.price && 'Price ' + number(item.price), number(item.amount ?? item.total) + ' ' + item.currency]
      .filter(Boolean).join(' · ')).join('\n') || 'No records';
  }
  const preview = result.status === 'confirmation_required';
  return [preview && 'Preview only', result.direction || result.side, result.number && '#' + result.number,
    result.symbol || args.symbol, result.quantity && number(result.quantity) + ' shares',
    result.limitPrice && 'Limit ' + number(result.limitPrice) + ' USD',
    result.maxUnitPrice && 'Cap ' + number(result.maxUnitPrice) + ' USD',
    result.estimatedTotal && 'Estimated ' + number(result.estimatedTotal) + ' USD',
    result.alerts?.above && 'Alert above ' + result.alerts.above + ' USD',
    result.alerts?.below && 'Alert below ' + result.alerts.below + ' USD',
    result.bank || args.bank, result.last4 && 'Ending ' + result.last4, result.amount && number(result.amount) + ' USD',
    !preview && result.status?.replaceAll('_', ' '), result.hint].filter(Boolean).join(' · ');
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
      for (const call of personal) {
        for (const order of stockOrders(call)) {
          const key = agent.name + ':' + instance + ':' + order.number;
          if (!orders.has(key)) orders.set(key, {call, instance, order});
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
  feed('stock-orders', recent.map(({call, instance, order}) => {
    const heading = `#${order.number} · ${order.side} ${order.symbol} · ${order.status.replaceAll('_', ' ')}`;
    const details = [instance, order.kind === 'SYSTEM' ? 'Direct purchase' : 'Limit order',
      `Filled ${number(order.filled_quantity)} / ${number(order.quantity)} shares`];
    if (order.limit_price != null) details.push('Limit ' + number(order.limit_price) + ' USD');
    if (order.average_fill_price != null) details.push('Average ' + number(order.average_fill_price) + ' USD');
    return activityRow(call, heading, details.join(' · '));
  }), 'No submitted orders observed.');
  const activity = calls.filter(call => !stockOrders(call).length &&
    !['stock.cash', 'stock.positions'].includes(call.tool)).slice(0, 12);
  feed('stock-events', activity.map(call => activityRow(call, call.tool.slice(6).replaceAll('-', ' '), stockAction(call))),
    'Account changes, transfers, quotes and order previews will appear here.');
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
    const items = ok && Array.isArray(result.notifications) ? result.notifications : null;
    return activityRow(call, 'Read notifications' + (items ? ' · ' + items.length : ''),
      (items || []).slice(0, 4).map(item => String(item.type || 'notification').replaceAll('_', ' ') + (item.from ? ' from ' + item.from : '')).join('\n'));
  }
  if (action === 'search') {
    const found = ok ? [...(result.people || []).map(person => person.account), ...(result.hashtags || []).map(tag => tag.tag)] : [];
    return activityRow(call, 'Searched "' + (args.query || '') + '"', found.join(' · ') || (ok ? 'Nothing found.' : ''));
  }
  return activityRow(call, action.replaceAll('_', ' '), '');
}
function renderSocial() {
  const calls = allCalls().filter(call => namespace(call) === 'social');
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
      article.append(node('h3', '', 'Chat with ' + chatName(call.result.contact)),
        node('div', 'mail-meta', message.sender + ' · ' + clock(message.time)),
        node('pre', 'mail-body', message.text));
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
  if (call?.tool?.startsWith('cloud.')) {
    const article = node('article', 'mail-message');
    article.append(node('h3', '', cloudHeading(call)), node('div', 'mail-meta', cloudDescription(call)));
    if (call.error) article.append(node('p', 'business-error', call.error));
    if (call.result?.preview) article.append(node('pre', 'mail-body', call.result.preview));
    panel.append(article);
  }
  panel.classList.toggle('hidden', !panel.childElementCount);
}

function selectResident(name) {
  selectedAgent = name;
  selectedCall = null;
  $('agent-filter').value = name;
  render();
}

function renderCards() {
  $('agents').replaceChildren(...state.agents.map(agent=>{
    const card=node('button','agent'+(agent.name===selectedAgent?' selected':'')); card.type='button'; card.setAttribute('aria-pressed',String(agent.name===selectedAgent)); card.dataset.agent=agent.name;
    card.title='Person ID: '+agent.name;
    const top=node('div','agent-top'); top.append(node('span','avatar',title(agent.name)[0].toUpperCase()));
    const identity=node('div'); const asn=agent.service.match(/^hnode_(\d+)_/); identity.append(node('span','agent-name',title(agent.name)),node('span','agent-address',agent.address||(asn?'AS '+asn[1]:'Address pending'))); top.append(identity);
    const last = agent.calls.at(-1);
    const tool = node('div', 'latest-tool', last ? 'Last call · ' + toolLabel(last) : 'No calls yet');
    const footer = node('div', 'agent-footer');
    const count = node('span');
    count.append(node('b', '', String(agent.tool_count)), ' calls');
    footer.append(count, node('span', '', agent.cycle ? 'Latest turn ' + agent.cycle : 'No turns yet'));
    card.append(top, badge(agent.status), tool, node('p', 'agent-task', agent.description), footer);
    card.addEventListener('click', () => selectResident(agent.name)); return card;
  }));
}
const needLabels = {hunger: 'Hunger', fatigue: 'Fatigue', insecurity: 'Insecurity', social: 'Social need'};

function needMeter(label, score) {
  const value = node('div', 'need-meter' + (score >= 3 ? ' elevated' : ''));
  const meter = node('meter');
  meter.max = 5;
  meter.value = score;
  meter.setAttribute('aria-label', label);
  value.append(meter, node('span', '', score.toFixed(3)));
  return value;
}

function sleepBadge(needs) {
  return needs.sleeping ? node('span', 'status asleep', 'Asleep') : node('span', 'status awake', 'Awake');
}

function savedTime(needs) {
  const time = Date.parse(needs.time);
  return Number.isFinite(time) ? new Date(time).toISOString().slice(0, 19).replace('T', ' ') : 'Unknown';
}

function renderNeeds() {
  const saved = state.agents.filter(agent => agent.needs).length;
  $('needs-count').textContent = saved + ' of ' + state.agents.length + ' residents';
  $('needs-rows').replaceChildren(...state.agents.map(agent => {
    const needs = agent.needs;
    const row = node('tr', agent.name === selectedAgent ? 'selected' : '');
    const person = node('button', 'need-person', title(agent.name));
    person.type = 'button';
    person.setAttribute('aria-pressed', String(agent.name === selectedAgent));
    const name = node('td');
    name.append(person);
    row.append(name);
    row.addEventListener('click', () => selectResident(agent.name));
    if (!needs) {
      const empty = node('td', 'needs-empty', 'No saved scores yet');
      empty.colSpan = 6;
      row.append(empty);
      return row;
    }
    const sleep = node('td');
    sleep.append(sleepBadge(needs));
    row.append(sleep);
    for (const [key, label] of Object.entries(needLabels)) {
      const cell = node('td');
      cell.append(needMeter(label, needs.scores[key]));
      row.append(cell);
    }
    row.append(node('td', 'time', savedTime(needs)));
    return row;
  }));
}

function renderNeedDetails(needs) {
  $('needs-sleep').replaceChildren(...(needs ? [sleepBadge(needs)] : []));
  $('needs-values').replaceChildren();
  $('needs-time').textContent = needs ? 'Saved ' + savedTime(needs) + ' UTC · Scale 0–5' : 'No saved scores yet';
  if (!needs) return;
  for (const [key, label] of Object.entries(needLabels)) {
    const row = node('div', 'need-row');
    row.append(node('span', '', label), needMeter(label, needs.scores[key]));
    $('needs-values').append(row);
  }
}

function renderDecisions() {
  const rows = [];
  for (const agent of state.agents) {
    // A decision can precede the framework's first turn or produce no turn at all.
    const observations = new Map();
    for (const event of agent.events) {
      const id = event.observation_id;
      if (event.event === 'soul_observing') observations.set(id, {...event});
      if (['soul_updated', 'soul_decision', 'soul_error'].includes(event.event)) {
        observations.set(id, {...observations.get(id), ...event});
      }
      if (event.event === 'waking' && observations.has(id)) observations.get(id).turn = event.cycle;
    }
    for (const observation of observations.values()) rows.push({...observation, resident: agent.name});
  }
  $('soul-panel').classList.toggle('hidden', !rows.length);
  $('soul-count').textContent = rows.length + (rows.length === 1 ? ' observation' : ' observations');
  rows.sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp));
  $('decisions').replaceChildren(...rows.map(event => {
    const row = node('tr');
    const status = event.event === 'soul_error' ? 'error' :
      event.event === 'soul_updated' ? 'updated' : event.decision || 'deciding';
    const inputs = (event.sources || []).map(source => systemNames[source] || source);
    if (event.retried) inputs.push('Retried once');
    if (event.feedback_count) inputs.push(plural(event.feedback_count, 'result'));
    const choice = node('td');
    choice.append(badge(status));
    const worldTime = Date.parse(event.simulation_time);
    const execution = {act: 'Not started', wait: 'No turn', error: 'No turn', deciding: '—'};
    const stage = event.turn ? 'Turn ' + event.turn + (event.step ? ' · Step ' + event.step : '') : execution[status];
    const summary = event.records !== undefined ? plural(event.records, 'new record') : event.objective;
    const goal = status === 'error' ? node('td', 'soul-goal business-error', event.error) :
      node('td', 'soul-goal', summary || '—');
    row.append(node('td', 'time', clock(event.timestamp)), node('td', '', title(event.resident)),
      node('td', 'mono', Number.isFinite(worldTime) ? new Date(worldTime).toISOString().slice(0, 19).replace('T', ' ') : '—'),
      node('td', 'soul-inputs', inputs.join(' · ') || '—'), choice, goal,
      node('td', '', stage));
    return row;
  }));
}
function renderModelRequests() {
  const rows = state.agents.flatMap(agent => agent.model_requests.map(req => ({...req, resident: agent.name})));
  rows.sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp));
  $('model-panel').classList.toggle('hidden', !rows.length);
  $('model-count').textContent = rows.length + ' requests · ' + rows.filter(failed).length + ' failed';
  $('model-requests').replaceChildren(...rows.map(req => {
    const row = node('tr');
    const status = node('td');
    status.append(badge(req.status === 'running' ? 'pending' : req.status));
    const elapsed = req.elapsed_ms ?? Date.now() - Date.parse(req.timestamp);
    const step = req.background ? 'Background' : req.turn == null ? '—' : req.turn + ' / ' + req.step;
    const info = [req.http_status, req.finish_reason, req.error].filter(Boolean).join(' · ');
    row.append(node('td', 'time', clock(req.timestamp)), node('td', '', title(req.resident)),
      node('td', '', step), node('td', 'mono', req.stage), node('td', 'number', number(req.input_chars)),
      node('td', 'number', req.input_tokens ?? '—'), node('td', 'number', req.output_tokens ?? '—'),
      node('td', 'number', duration({duration_ms: Math.max(0, elapsed)})), status, node('td', '', info || '—'));
    return row;
  }));
}
function renderCalls() {
  const calls = allCalls();
  $('call-count').textContent = calls.length + ' calls';
  const tools = [...new Set(calls.flatMap(operations).map(op => op.tool))].sort();
  if (tools.join(',') !== filterTools) {
    const filter = $('tool-filter');
    const previous = filter.value;
    filter.replaceChildren(new Option('All tools', ''), ...tools.map(tool => new Option(tool, tool)));
    filter.value = tools.includes(previous) ? previous : '';
    filterTools = tools.join(',');
  }
  const visible = calls.filter(call =>
    (!$('agent-filter').value || call.agent === $('agent-filter').value) &&
    operations(call).some(op => matchesSystem(op, $('service-filter').value) &&
      (!$('tool-filter').value || op.tool === $('tool-filter').value)) &&
    (!$('errors-only').checked || failed(call))).slice(0, 150);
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
      node('td', 'mono tool-name', toolLabel(call)), status, node('td', 'number mono', duration(call)));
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
    const {arguments: parameters, result, operations: grouped, ...detail} = chosen;
    if (grouped) detail.note = purchaseReceipts(chosen).length
      ? 'Payment confirmed. Other actions in this batch may be unverified.'
      : 'Shared output. Some commands may not have run.';
    $('call-arguments').textContent=JSON.stringify(grouped || parameters, null, 2);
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
  if (['email.send', 'email.reply', 'email.forward'].includes(call?.tool) && call.status === 'success') {
    messages = [{
      from: call.result.sender || title(call.agent),
      to: call.result.recipient || call.arguments.to || call.arguments.recipient,
      subject: call.result.subject || call.arguments.subject,
      body: call.arguments.body
    }];
  } else if (call?.tool === 'email.read' && call.status === 'success') {
    messages = [call.result];
  } else if (['email.inbox', 'email.sent', 'email.search', 'email.thread'].includes(call?.tool)) {
    messages = Array.isArray(call.result) ? call.result : Array.isArray(call.result?.messages) ? call.result.messages : [];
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
  const agent=state.agents.find(agent=>agent.name===selectedAgent);
  renderNeedDetails(agent?.needs);
  if (!agent) return;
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
    if (kind === 'soul_decision') label += ' · ' + labels[event.decision];
    if (event.cycle) label += ' · turn ' + event.cycle;
    if (event.seconds !== undefined) label += ' · ' + event.seconds + ' s';
    if ((kind === 'device_notification' || kind === 'notification_failed') && event.source) {
      label += ' · ' + (event.instance || event.source);
      if (event.type) label += ' · ' + event.type.replaceAll('_', ' ');
    }
    item.append(node('div','event-label',label),node('div','event-time',clock(event.timestamp))); return item;
  }));
  if (!events.length) $('events').append(node('p','task','Execution events will appear here.'));
}
// A notification can arrive mid-turn. Show only the next observation and its own turn.
function nextActivity(events, calls) {
  const next = events.find(event => event.event === 'soul_observing');
  if (!next) return [];
  const observation = events.filter(event => event.observation_id === next.observation_id);
  const update = observation.find(event => event.event === 'soul_updated');
  if (update) return ['Turn ' + update.turn + ' · Step ' + update.step + ' · ' + clock(update.timestamp)];
  const choice = observation.find(event => event.event === 'soul_decision');
  if (!choice) return [observation.some(event => event.event === 'soul_error') ? 'Decision failed' : 'Deciding'];
  const details = ['Next decision · ' + labels[choice.decision] + ' · ' + clock(choice.timestamp)];
  const wake = observation.find(event => event.event === 'waking');
  if (!wake || choice.decision === 'wait') return details;
  details.push('Turn ' + wake.cycle + ' · ' + clock(wake.timestamp));
  const end = events.slice(events.indexOf(wake) + 1).find(event =>
    ['moment_completed', 'moment_failed', 'resting', 'soul_observing'].includes(event.event));
  const call = calls.find(c => c.start >= Date.parse(wake.timestamp) && (!end || c.start < Date.parse(end.timestamp)));
  if (call) details.push('Next tool ' + call.tool + ' · ' + clock(call.start));
  return details;
}
function renderNotifications() {
  const rows = [];
  for (const agent of state.agents) {
    // An operation already in progress when a notification arrived does not count.
    const calls = agent.calls.map(call => ({tool: toolLabel(call), start: Date.parse(call.timestamp) - (call.duration_ms ?? call.batch_duration_ms ?? 0)}))
      .sort((a, b) => a.start - b.start);
    for (const [index, event] of agent.events.entries()) {
      if (!['device_notification', 'reminder_received', 'soul_stimulus', 'notification_failed'].includes(event.event)
          || event.source === 'device') continue;
      const failure = event.event === 'notification_failed';
      const source = event.event === 'soul_stimulus' ? 'Internal need' : systemNames[event.source] || event.source;
      const item = node('article', 'business-event');
      const heading = node('div', 'business-event-heading');
      heading.append(node('strong', '', title(agent.name) + ' · ' + source),
        node('small', 'business-meta', clock(event.timestamp)));
      item.append(heading, node('p', failure ? 'business-error' : 'business-text',
        event.needs?.join(', ') || event.text || event.error || (event.type || event.event).replaceAll('_', ' ')));
      if (!failure) {
        const details = [(event.type || 'reminder').replaceAll('_', ' '),
          ...nextActivity(agent.events.slice(index + 1), calls)];
        item.append(node('small', 'business-meta', details.join(' · ')));
      }
      rows.push({item, time: event.timestamp || ''});
    }
  }
  $('notification-count').textContent = rows.length + ' events';
  feed('notifications', rows.sort((a, b) => b.time.localeCompare(a.time)).map(row => row.item),
    'No device notifications in the current log window.');
}

// The physical-world checkout returns an order only after it verifies payment and delivery.
// A shell batch may have a valid receipt even if a later action failed.
function purchaseReceipts(call) {
  if (!operations(call).some(op => op.tool === 'game.buy')) return [];
  const results = [];
  if (typeof call.result === 'string') {
    for (const line of call.result.split('\n')) {
      if (!line.trimStart().startsWith('{')) continue;
      try { results.push(JSON.parse(line)); } catch { /* Other output in the batch. */ }
    }
  } else results.push(call.result);
  return results.filter(r => r?.action_status === 'completed' && r.order &&
    Number.isSafeInteger(r.amountMinor) && r.amountMinor >= 0);
}

function paidOrders() {
  const orders = new Map();
  for (const agent of state.agents) {
    for (const sale of agent.sales) {
      const key = sale.shop + ':' + sale.id;
      orders.set(key, {...sale, agent: agent.name});
    }
  }
  for (const agent of state.agents) {
    for (const call of agent.calls) {
      for (const receipt of purchaseReceipts(call)) {
        const key = agent.shop + ':' + receipt.order;
        const order = orders.get(key);
        const product = receipt.result?.match(/，(.+)已放入背包。$/u)?.[1];
        const requested = call.tool === 'game.buy' && call.arguments?.command?.replace(/^buy\s+/i, '');
        orders.set(key, {
          id: receipt.order, agent: agent.name, observed_at: call.timestamp, call,
          title: product || order?.title || requested || 'Supermarket purchase',
          sellers: order?.sellers?.length ? order.sellers : ['Supermarket'],
          amount: receipt.amountMinor / 100, currency: 'USD'
        });
      }
    }
  }
  return [...orders.values()].sort((a, b) => Date.parse(b.observed_at) - Date.parse(a.observed_at) ||
    Number(b.id) - Number(a.id));
}

function renderSales(sales = paidOrders()) {
  const enabled = sales.length > 0 || state.agents.some(a => a.tools.includes('shop'));
  $('shop-panel').classList.toggle('hidden', !enabled);
  $('payment-link').classList.toggle('hidden', !enabled);
  $('payment-count').textContent = sales.length;
  if (!enabled) return;
  const buyer = $('buyer-filter').value;
  const rows = sales.filter(sale => !buyer || sale.agent === buyer);
  const totals = new Map(), products = new Map();
  for (const sale of rows) {
    totals.set(sale.currency, (totals.get(sale.currency) || 0) + Math.round(Number(sale.amount) * 100));
    products.set(sale.title, (products.get(sale.title) || 0) + 1);
  }
  $('sale-total').textContent = [...totals].map(([currency, cents]) =>
    currency + ' ' + (cents / 100).toFixed(2)).join(' · ') || 'No confirmed purchases yet';
  $('sale-count').textContent = rows.length + (rows.length === 1 ? ' order' : ' orders');
  $('sale-products').replaceChildren(...[...products].sort((a,b) => b[1] - a[1])
    .map(([product, count]) => node('span', '', product + ' × ' + count)));
  $('sale-list').classList.toggle('hidden', !rows.length);
  $('sales').replaceChildren(...rows.map(sale => {
    const row = node('tr');
    const status = node('td');
    status.append(node('span', 'status success', 'Paid'));
    const order = node('td');
    const label = '#' + sale.id;
    if (sale.call) {
      const link = node('button', 'observation-link', label + ' ↗');
      link.title = 'Inspect purchase receipt';
      link.addEventListener('click', () => openCall(sale.call));
      order.append(link);
    } else order.textContent = label;
    const date = new Date(sale.observed_at);
    const when = date.toLocaleDateString([], {month: 'short', day: 'numeric'}) + ' ' + clock(sale.observed_at);
    row.append(node('td', 'time', when), node('td', '', title(sale.agent)),
      node('td', 'purchase-title', sale.title), node('td', '', sale.sellers.join(', ') || 'Marketplace'),
      node('td', 'number mono', sale.currency + ' ' + Number(sale.amount).toFixed(2)), status, order);
    return row;
  }));
}
$('buyer-filter').addEventListener('change', () => renderSales());
function render() {
  if (!state.agents.some(agent=>agent.name===selectedAgent)) selectedAgent=state.agents[0]?.name;
  $('nav-count').textContent=String(state.agents.length);
  $('stat-working').textContent=state.agents.filter(a=>['deciding','ready','running'].includes(a.status)).length;
  $('stat-waiting').textContent=state.agents.filter(a=>['starting','resting','recovering','container_paused'].includes(a.status)).length;
  $('stat-completed').textContent=state.agents.filter(a=>['completed','failed','decision_failed','stopped','not_started'].includes(a.status)).length;
  $('stat-failures').textContent=state.agents.reduce((sum,a)=>sum+a.failure_count,0);
  const names = state.agents.map(a => a.name + ':' + a.display_name).join(',');
  if (names !== filterNames) {
    for (const id of ['agent-filter', 'buyer-filter']) {
      const previous = $(id).value;
      $(id).replaceChildren(new Option('All residents', ''), ...state.agents.map(a => new Option(a.display_name, a.name)));
      $(id).value = state.agents.some(a => a.name === previous) ? previous : '';
    }
    filterNames = names;
  }
  const fresh=state.updated&&Date.now()-Date.parse(state.updated)<20000&&!state.error;
  $('connection').textContent=state.error?'Observation unavailable':fresh?'Live observation':state.updated?'Observation delayed':'Connecting';
  $('live-indicator').className='live-indicator '+(fresh?'live':state.error?'offline':'');
  $('updated').textContent=state.updated?'Updated '+clock(state.updated):'Waiting for an observation';
  $('error-banner').classList.toggle('hidden',!state.error);$('error-banner').textContent=state.error||'';
  const sales = paidOrders();
  const openPayments = location.hash === '#shop-panel' && $('shop-panel').classList.contains('hidden');
  renderCards();renderNeeds();renderDecisions();renderModelRequests();renderSystems(sales);renderCalls();renderDetails();
  renderNotifications();renderSales(sales);renderChat();renderCloud();renderStock();renderSocial();
  renderResources();
  if (openPayments) $('shop-panel').scrollIntoView();
}
$('resource-sort').addEventListener('change', renderResources);
for(const id of ['agent-filter','service-filter','tool-filter','errors-only'])$(id).addEventListener('change',()=>{selectedCall=null;renderSystems();renderCalls();});
async function refresh() {
  try { const response=await fetch('/api/state',{signal:AbortSignal.timeout(12000)});if(!response.ok)throw new Error('Dashboard returned HTTP '+response.status);state=await response.json();render(); }
  catch(error) { $('connection').textContent='Dashboard disconnected';$('live-indicator').className='live-indicator offline';$('error-banner').textContent=String(error);$('error-banner').classList.remove('hidden'); }
  finally { setTimeout(refresh,2000); }
}
refresh();
