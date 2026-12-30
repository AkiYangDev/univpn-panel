const $ = (id) => document.getElementById(id),
  icon = (id) => '<svg><use href="#' + id + '"/></svg>';
if (location.hash) {
  sessionStorage.setItem('access', location.hash.slice(1));
  history.replaceState(null, '', '/');
}
let stopped = false;
let key = sessionStorage.getItem('access'),
  latest,
  expanded = false,
  hiddenOTP = 0,
  toastTimer,
  reading = false;
const esc = (s) =>
  String(s)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
const clock = (t) => new Date(t * 1000).toLocaleTimeString('zh-CN', { hour12: false });
async function api(name, body = {}) {
  let r;
  try {
    r = await fetch('/' + name, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Panel': key || '' },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(['open', 'diagnose'].includes(name) ? 24000 : 6000),
    });
  } catch {
    throw Error('无法连接本机面板，请重新打开服务器 VPN。');
  }
  if (!r.ok)
    throw Error(
      r.status === 403
        ? '本次访问已失效，请从托盘或桌面重新打开服务器 VPN。'
        : '后台连接中断，请重新打开桌面快捷方式。',
    );
  return r.json();
}
function toast(text) {
  clearTimeout(toastTimer);
  $('toast').textContent = text;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => ($('toast').hidden = true), 3400);
}
function color(h) {
  return h.ms === null ? 'na' : h.ms > 0 ? 'ok' : 'fail';
}
function historyTime(at, now) {
  const d = new Date(at * 1000);
  return (
    (d.toDateString() === new Date(now * 1000).toDateString()
      ? ''
      : d.getMonth() + 1 + '/' + d.getDate() + ' ') + clock(at)
  );
}
function reliability(n) {
  const s = n.stats;
  if (!s) return '';
  const ratio = s.samples ? (((s.samples - s.down) * 100) / s.samples).toFixed(2) + '%' : '—';
  return (
    '<details class="reliability" id="r' +
    n.id +
    '"><summary>近 7 天可达率 <b>' +
    ratio +
    '</b>' +
    icon('down') +
    '</summary>' +
    '<p>巡检 ' +
    s.samples +
    ' 轮，整组不可达 ' +
    s.down +
    ' 轮。至少一台 SSH 可达即计为可达。</p>' +
    '<p>中断 ' +
    s.incidents +
    ' 次，恢复 ' +
    s.restored +
    ' 次。自动尝试 ' +
    s.auto +
    ' 次，手动 ' +
    s.manual +
    ' 次。' +
    (n.kind === 'uvpn' ? '验证提示 ' + s.otp + ' 次。' : '') +
    '</p></details>'
  );
}
function outOfDate(n, now) {
  return !!n.at && (now - n.at > 120 || now < n.at);
}
function canOpen(n, now) {
  return n.link && !n.busy && !n.otp && !!n.at && !outOfDate(n, now);
}
function gateway(n, now) {
  const i = n.id,
    good = n.hosts.filter((h) => h.ms > 0).length;
  const phase = n.otp
    ? '等待验证'
    : n.busy
      ? '正在连接'
      : outOfDate(n, now)
        ? '待复检'
        : n.phase === '全部可达' && !n.link
          ? '链路异常'
          : n.phase;
  const tone =
    phase === '全部可达' ? 'ok' : phase === '检查中' ? 'na' : phase === '已断开' ? 'fail' : 'amber';
  const can =
    ['已断开', '链路异常', 'SSH 超时'].includes(n.phase) &&
    !n.active &&
    !(n.kind === 'official' && n.link);
  let note = n.msg;
  if (!note && can)
    note = n.auto ? (n.fail < 3 ? '连续三轮不可达后尝试恢复' : '等待下轮检测') : '自动维护已暂停';
  if (!good && !n.busy && !n.otp && n.at) {
    if (n.kind === 'official' && n.link) note = note || '网关仍连接，等待内网恢复';
    else if (n.active) note = '仍有代理连接，保留当前会话';
    else if (n.auto && n.hold) note = '自动登录已暂停。' + note;
    else if (n.auto && n.retry)
      note += '。' + (n.retry > now ? '最早 ' + clock(n.retry) + ' 重试' : '等待下轮巡检');
    if (n.since && note) note += '（首次异常 ' + historyTime(n.since, now) + '）';
  }
  const badLogin = n.hosts.filter((h) => h.ms > 0 && authProblem(h));
  if (badLogin.length && !n.busy && !n.otp)
    note = badLogin[0].alias + ' · ' + badLogin[0].login.result + '，请查看诊断';
  if (n.recheck && !n.busy && !n.hold && !n.otp)
    note = (note || '等待复检') + ' · 约 ' + n.recheck + ' 秒后复检';
  const act = (a, t, c = '', label = '') =>
    '<button class="' +
    c +
    '" data-action="' +
    a +
    '" data-id="' +
    i +
    '"' +
    (label ? ' title="' + label + '" aria-label="' + label + '"' : '') +
    '>' +
    t +
    '</button>';
  const client =
    n.kind === 'official'
      ? act('open', 'UniVPN' + icon('outside'), 'open', '打开 UniVPN')
      : 'SOCKS5 <span>' + n.port + '</span>';
  const action = n.otp
    ? act('enter', '输入验证码', 'primary')
    : n.busy
      ? ''
      : can
        ? act('connect', '恢复连接', 'primary')
        : '';
  return (
    '<article><div class="bar identity"><h3>' +
    esc(n.name) +
    '</h3>' +
    '<span class="state ' +
    tone +
    '">' +
    (phase === '全部可达' ? '已连接' : esc(phase)) +
    '</span>' +
    act('check', icon('refresh'), 'check', '检测 ' + n.name) +
    '</div><div class="gateway">' +
    act('gate', n.gate + icon('copy'), 'gate', '复制网关 ' + n.gate) +
    '<div class="line"><div>' +
    client +
    (n.at && !n.link ? '（未连接）' : '') +
    '</div>' +
    '<button class="switch" role="switch" aria-label="' +
    n.name +
    ' 自动维护" aria-checked="' +
    n.auto +
    '" data-action="toggle" data-id="' +
    i +
    '">自动维护<span></span></button></div>' +
    (note || action ? '<div class="note">' + esc(note || '') + action + '</div>' : '') +
    '<div class="tools">' +
    reliability(n) +
    act('diagnose', '诊断', 'diagnose', '诊断 ' + n.name) +
    '</div>' +
    '</div></article>'
  );
}
let order = 0,
  view = 'network',
  problems = false;
function authProblem(h) {
  return h.login?.at && h.login.result !== '已验证';
}
function authTitle(h) {
  if (!h.login) return '';
  const r = h.login;
  const timing = r.elapsed != null ? ' · 登录及命令共 ' + r.elapsed + ' 秒' : '';
  return 'SSH 登录' + (r.at ? ' ' + clock(r.at) : '') + ' · ' + r.result + timing;
}
function terminalButton(h, id, index, label = '') {
  const offline = !(h.ms > 0);
  const title = offline
    ? '等待 SSH 恢复后再连接'
    : h.ssh
      ? '打开 SSH · ' + h.ssh
      : '请先在配置中填写 SSH 用户名';
  return (
    '<button class="terminal" data-verified="' +
    (!offline && h.login?.result === '已验证' ? 'ok' : authProblem(h) ? 'error' : 'unknown') + '" ' +
    (offline ? 'disabled ' : '') +
    'data-terminal="' +
    id +
    '" data-host="' +
    index +
    '" data-target="' +
    id +
    '-' +
    h.ip +
    '" title="' +
    esc(h.login ? title + ' · ' + authTitle(h) : title) +
    '" aria-label="SSH 登录 ' +
    h.ip +
    '"><svg viewBox="0 0 20 20"><rect x="1" y="3" width="18" height="14" rx="2"/><path d="m5 7 3 3-3 3m5 0h4"/></svg>' +
    label +
    '</button>'
  );
}

const launching = new Set();
async function openTerminal(b) {
  const id = Number(b.dataset.terminal),
    host = Number(b.dataset.host),
    target = b.dataset.target;
  const h = latest.nodes[id]?.hosts[host];
  if (!h || target !== id + '-' + h.ip) return toast('服务器清单已变更，请刷新后重试');
  if (!h.ssh)
    return explain(
      '还未配置 SSH',
      '打开「管理本机配置」，按 IP、别名、SSH 用户名的顺序填写这一行，再保存。',
    );
  if (launching.has(target)) return;
  launching.add(target);
  b.disabled = true;
  try {
    await act('ssh', { id, host, resume: $('resumeSSH').checked });
  } finally {
    setTimeout(() => {
      launching.delete(target);
      b.disabled = false;
    }, 750);
  }
}

function serverList(nodes, now = latest.clock) {
  const q = $('find').value.trim().toLowerCase();
  const env = $('environment');
  const names = JSON.stringify(nodes.map((n) => n.name));
  if (env.dataset.keys !== names) {
    const saved = env.value;
    env.replaceChildren(
      new Option('全部环境', ''),
      ...nodes.map((n) => new Option(n.name, String(n.id))),
    );
    env.value = saved;
    env.dataset.keys = names;
  }
  const group = env.value;
  const hosts = nodes.flatMap((n) =>
    n.hosts.map((h, index) => ({
      ...h,
      index,
      env: n.name,
      id: n.id,
      ms: canOpen(n, now) || (h.ms < 0 && !outOfDate(n, now)) ? h.ms : null,
      stale: outOfDate(n, now),
    })),
  );
  const limit = Math.max(50, Math.ceil(Math.max(...hosts.map((h) => h.ms || 0)) / 50) * 50);
  const rows = hosts.filter(
    (h) =>
      (group === '' || String(h.id) === group) &&
      (!problems || !(h.ms > 0) || authProblem(h)) &&
      [h.ip, h.alias, h.env].some((v) => v.toLowerCase().includes(q)),
  );
  const good = rows.filter((h) => h.ms > 0).length;
  $('summary').textContent = problems ? rows.length + ' 台异常' : good + ' / ' + rows.length + ' 可达';
  if (rows.length && rows.every((h) => h.stale)) $('summary').textContent = '数据已过期';
  else if (rows.length && rows.every((h) => !nodes[h.id].at)) $('summary').textContent = '检测中';
  const authFailures = rows.filter((h) => h.ms > 0 && authProblem(h)).length;
  const verified = rows.filter((h) => h.ms > 0 && h.login?.result === '已验证').length;
  if (!problems && rows.some((h) => h.login) && good) {
    $('summary').textContent += authFailures
      ? ' · ' + authFailures + ' 台验证异常'
      : ' · ' + verified + ' 台登录已验证';
  }
  $('summary').classList.toggle('issue', good < rows.length || authFailures > 0);
  env.title = group === '' ? '按环境筛选' : nodes[Number(group)].name;
  if (order) rows.sort((a, b) => (b.ms <= 0) - (a.ms <= 0) || order * (a.ms - b.ms));
  const html = rows
    .map((h, j) => {
      const start = !j || rows[j - 1].id !== h.id,
        showEnv = start || order;
      const elapsed = h.stale
        ? '已过期'
        : h.ms > 0
          ? h.ms + ' <small>ms</small>'
          : h.ms === null
            ? '未检测'
            : '超时';
      const graph =
        h.ms > 0
          ? '<svg aria-hidden="true" viewBox="0 0 100 4" preserveAspectRatio="none"><rect width="100" height="4" rx="2"/><rect width="' +
            ((100 * h.ms) / limit).toFixed(2) +
            '" height="4" rx="2"/></svg>'
          : '';
      return (
        '<div class="cols row ' +
        color(h) +
        (start && j && !order ? ' group' : '') +
        '">' +
        '<span class="env" title="' +
        esc(h.env) +
        '">' +
        (showEnv ? esc(h.env) : '') +
        '</span>' +
        '<button class="host" data-ip="' +
        h.ip +
        '" aria-label="' +
        h.env +
        ' 复制 IP ' +
        h.ip +
        '" title="复制 IP">' +
        h.ip +
        icon('copy') +
        '</button>' +
        '<div class="sshCell">' +
        (h.alias === h.ip
          ? '<span class="unset">—</span>'
          : '<button class="alias" data-alias="' +
            esc(h.alias) +
            '" title="复制 ' +
            esc(h.alias) +
            '"><span>' +
            esc(h.alias) +
            '</span>' +
            icon('copy') +
            '</button>') +
        terminalButton(h, h.id, h.index) +
        '</div>' +
        '<div class="latency" title="从建立连接到收到 SSH 标识，含代理耗时。当前满刻度 ' +
        limit +
        ' ms">' +
        graph +
        '<span>' +
        elapsed +
        '</span></div></div>'
      );
    })
    .join('');
  const sig = JSON.stringify([rows, order, limit, problems, q]);
  if ($('servers').dataset.key !== sig) {
    const focused = document.activeElement;
    const selector = focused.hasAttribute('data-terminal')
      ? '[data-terminal="' + focused.dataset.terminal + '"][data-host="' + focused.dataset.host + '"]'
      : focused.dataset.ip
        ? '[data-ip="' + focused.dataset.ip + '"]'
        : focused.dataset.alias
          ? '[data-alias="' + CSS.escape(focused.dataset.alias) + '"]'
          : null;
    $('servers').innerHTML =
      html ||
      '<p class="empty">' +
        (problems && !q ? '当前范围内没有异常' : '没有匹配的服务器') +
        '<button data-clear>清除筛选</button></p>';
    $('servers').dataset.key = sig;
    if (selector) $('servers').querySelector(selector)?.focus({ preventScroll: true });
  }
}
function renderEvents(d) {
  const selection = $('eventFilter').value;
  const options = [...new Set([...d.nodes.map((n) => n.name), ...d.events.map((e) => e.title)])];
  const select = $('eventFilter');
  if (select.dataset.keys !== JSON.stringify(options)) {
    select.replaceChildren(new Option('全部环境', ''), ...options.map((t) => new Option(t, t)));
    if (options.includes(selection)) select.value = selection;
    select.dataset.keys = JSON.stringify(options);
  }
  const list = d.events.filter((e) => !$('eventFilter').value || e.title === $('eventFilter').value);
  $('events').innerHTML =
    list
      .slice(0, expanded ? 100 : 12)
      .map(
        (e) =>
          '<div class="event"><time>' +
          historyTime(e.at, d.clock) +
          '</time><b>' +
          esc(e.title) +
          '</b><span>' +
          esc(e.msg) +
          '</span></div>',
      )
      .join('') || '<p class="empty">暂无记录</p>';
  $('expand').hidden = list.length <= 12;
  $('expand').textContent = expanded ? '收起记录' : '展开记录';
}
function render(d) {
  const nodes = d.nodes,
    otp = nodes.find((n) => n.otp);
  const stamp = Math.min(...nodes.map((n) => n.at)),
    stale = nodes.some((n) => outOfDate(n, d.clock));
  $('live').dataset.mode = stale ? 'warn' : d.scanning ? 'busy' : 'ok';
  $('live').textContent = stale ? '巡检超时' : d.scanning ? '检测中' : '上次巡检';
  $('stats').textContent =
    nodes.filter((n) => canOpen(n, d.clock)).length + ' / ' + nodes.length + ' 已连接';
  $('stamp').textContent = stamp ? clock(stamp) : '';
  if (!idleView) $('scan').disabled = d.scanning;
  $('scan').classList.toggle('working', idleView ? !!snapshot?.busy : d.scanning);
  const html = nodes.map((n) => gateway(n, d.clock)).join('');
  if (html !== $('grid').dataset.html) {
    const opened = nodes.map((n) => $('r' + n.id)?.open);
    const focused = document.activeElement.closest('#grid button,#grid summary');
    const selector = focused?.dataset.action
      ? '[data-action="' + focused.dataset.action + '"][data-id="' + focused.dataset.id + '"]'
      : focused
        ? '#' + focused.parentElement.id + ' summary'
        : null;
    $('grid').innerHTML = html;
    $('grid').dataset.html = html;
    nodes.forEach((n, i) => {
      if ($('r' + n.id)) $('r' + n.id).open = !!opened[i];
    });
    if (selector) $('grid').querySelector(selector)?.focus({ preventScroll: true });
  }
  serverList(nodes, d.clock);
  renderEvents(d);
  if (view === 'timeline') loadQuality();
  if (idleView) paintIdle();
  const modal = $('otp');
  $('pendingCode').hidden = !otp;
  updateCountdown(otp, d.clock);
  if (otp) {
    $('pendingCode').onclick = () => promptCode(otp);
  }
  const current = nodes.find(
    (n) => n.otp && String(n.id) === modal.dataset.target && String(n.expiry) === modal.dataset.expiry,
  );
  if (modal.open && !current) modal.close();
  if (!modal.open && otp && hiddenOTP !== otp.id + '-' + otp.expiry) promptCode(otp);
}
let challenge, countdown;
const baseTitle = document.title;
function tickCode() {
  if (!challenge) return;
  const { name, until } = challenge;
  const left = Math.max(0, Math.ceil((until - Date.now()) / 1000));
  const msg = left ? '剩余 ' + left + ' 秒' : '本次验证已超时';
  $('pendingCode').textContent = name + ' 等待验证 · ' + msg + (left ? '　输入验证码' : '');
  $('pendingCode').disabled = !left;
  $('ttl').textContent = msg;
  $('ttl').classList.toggle('ending', left <= 20);
  $('send').disabled = !left;
  document.title = name + ' · ' + msg + ' · ' + baseTitle;
  if (!left) clearInterval(countdown);
}
function updateCountdown(n, clock) {
  clearInterval(countdown);
  if (!n) {
    challenge = null;
    document.title = baseTitle;
    $('send').disabled = false;
    return;
  }
  const key = n.id + '-' + n.expiry;
  const until = Date.now() + (n.expiry - clock) * 1000;
  challenge = {
    key,
    name: n.name,
    until: challenge?.key === key ? Math.min(challenge.until, until) : until,
  };
  countdown = setInterval(tickCode, 1000);
  tickCode();
}
function promptCode(n) {
  $('otp').dataset.target = n.id;
  $('otp').dataset.expiry = n.expiry;
  $('code').value = '';
  $('otp-title').textContent = n.name + ' 二次验证';
  tickCode();
  $('codeError').hidden = true;
  $('notice').close();
  $('otp').showModal();
  $('code').focus();
}
function applyFilters() {
  if (latest) serverList(latest.nodes);
}
$('find').oninput = $('environment').onchange = applyFilters;
function setProblems(value) {
  problems = value;
  $('problems').setAttribute('aria-pressed', String(value));
  applyFilters();
}
$('problems').onclick = () => setProblems(!problems);
document.addEventListener('keydown', (e) => {
  if (
    (view === 'network' || idleView) &&
    e.key === '/' &&
    !$('otp').open &&
    !$('notice').open &&
    !e.ctrlKey &&
    !e.metaKey &&
    e.target.tagName !== 'INPUT'
  ) {
    e.preventDefault();
    const field = $(idleView ? 'poolFind' : 'find');
    field.focus();
    field.select();
  }
});
$('sort').onclick = () => {
  order = order === 0 ? 1 : order === 1 ? -1 : 0;
  $('sort').innerHTML = '握手耗时' + icon(order ? 'arrow' : 'switcher');
  $('sort').dataset.order = order;
  $('sort').title =
    order === 1 ? '当前升序，点按降序' : order === -1 ? '当前降序，点按恢复分组' : '按握手耗时排序';
  if (latest) serverList(latest.nodes);
};
async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast('已复制 ' + text);
  } catch {
    toast(text);
  }
}
$('servers').onclick = (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.disabled) return;
  if (b.hasAttribute('data-clear')) {
    $('find').value = '';
    $('environment').value = '';
    setProblems(false);
    $('find').focus();
    return;
  }
  if (b.hasAttribute('data-terminal')) return openTerminal(b);
  copy(b.dataset.ip || b.dataset.alias);
};
$('eventFilter').onchange = () => {
  expanded = false;
  if (latest) renderEvents(latest);
};
async function refresh() {
  if (reading) return;
  reading = true;
  try {
    const data = await api('state');
    if (stopped) return;
    const firstState = !latest;
    latest = data;
    render(data);
    if (firstState && idleView && !idleBusy) loadIdle('view');
    $('warn').hidden = true;
    for (const id of ['connections', 'inventory', 'history', 'scan']) $(id).inert = false;
  } catch (e) {
    if (stopped) return;
    updateCountdown(null);
    $('pendingCode').hidden = true;
    if ($('otp').open) $('otp').close();
    for (const id of ['connections', 'inventory', 'history', 'scan']) $(id).inert = true;
    $('stamp').textContent = '';
    $('warn').textContent = e.message + (latest ? ' 下方为上次结果。' : '');
    $('warn').hidden = false;
    $('live').dataset.mode = 'warn';
    $('live').textContent = '后台不可达';
    $('summary').textContent = '无法更新状态';
  } finally {
    reading = false;
  }
}
async function act(name, body) {
  try {
    let result = await api(name, body);
    if (!result) throw Error('连接状态已变化，请刷新后重试');
    if (result.message) toast(result.message);
    else if (!result.ok) toast('请检查状态或稍后重试');
    else if (name === 'scan')
      toast(body.id === undefined ? '已请求检测全部环境' : '已请求检测 ' + latest.nodes[body.id].name);
    await refresh();
    setTimeout(refresh, 850);
  } catch (e) {
    toast(e.message);
  }
}
$('grid').onclick = async (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  const { action: a, id } = b.dataset;
  if (a === 'diagnose') {
    explain(latest.nodes[id].name + ' · 连接诊断', '正在检查本机网络和网关…');
    const ticket = ++diagnostic;
    try {
      const data = await api('diagnose', { id: Number(id) });
      if (ticket === diagnostic) $('explain').textContent = data.message;
    } catch (err) {
      if (ticket === diagnostic) $('explain').textContent = err.message;
    }
    return;
  }
  if (a === 'gate') return copy(latest.nodes[id].gate);
  if (a === 'enter') {
    promptCode(latest.nodes[id]);
    return;
  }
  if (a === 'check') return act('scan', { id: Number(id) });
  b.disabled = true;
  await act(a, { id: Number(id) });
  b.disabled = false;
};
$('scan').onclick = () => (idleView ? loadIdle('refresh') : act('scan', {}));
$('expand').onclick = () => {
  expanded = !expanded;
  if (latest) render(latest);
};
$('otp').onclose = () => {
  if (!$('otp').open) $('code').value = '';
};
function deferCode() {
  hiddenOTP = $('otp').dataset.target + '-' + $('otp').dataset.expiry;
  $('otp').close();
}
$('otp').oncancel = deferCode;
$('later').onclick = deferCode;
$('code').oninput = () => ($('codeError').hidden = true);
$('send').onclick = async () => {
  const code = $('code').value.trim();
  if (!/^\d{4,8}$/.test(code)) {
    $('codeError').hidden = false;
    $('code').focus();
    return;
  }
  $('code').value = '';
  deferCode();
  await act('otp', {
    id: Number($('otp').dataset.target),
    expiry: Number($('otp').dataset.expiry),
    code,
  });
};
$('code').onkeydown = (e) => {
  if (e.key === 'Enter') $('send').click();
};

// The inventory has no background refresh timer. Only a visible request starts SSH.
let idleView = false,
  idleBusy = false,
  snapshot = null,
  filterFree = false,
  timer,
  nextState,
  lastPaint = '';
const chipClass = { F: 'F', B: 'B', '!': 'alarm', '?': 'unknown' };
const chipName = { F: '空闲', B: '占用', '!': '告警', '?': '未知' };
function criteria() {
  return {
    minutes: Number($('duration').value),
    minimum: Math.min(1024, Math.max(0, Math.floor(Number($('hbm').value)))),
    count: Number($('minCards').value),
  };
}
function eligibleCards(r, rule) {
  if (r.pending || r.error || !r.cards || !$('hbm').validity.valid) return [];
  const frames = r.frames || [[r.at, r.cards, (r.devices || []).map((m) => m.free)]];
  if (!frames.length) return [];
  const start = frames.at(-1)[0] - rule.minutes * 60;
  const index = frames.findLastIndex((f) => f[0] <= start);
  if (index < 0) return [];
  return Array.from({ length: 8 }, (_, j) => j).filter((j) =>
    frames
      .slice(index)
      .every(([, cards, mem]) => cards[j] === 'F' && (!rule.minimum || mem[j] >= rule.minimum * 1024)),
  );
}
function describe(r) {
  const chips = Array.from(r.cards || '????????');
  const free = chips.filter((x) => x === 'F').length;
  const all = free === 8 && !r.error;
  const alert = chips.includes('!');
  const unknown = chips.includes('?');
  const label = r.pending
    ? '采集中'
    : r.error ||
      (alert ? '有告警' : unknown ? '未确认' : all ? '整机空闲' : free ? '部分空闲' : '已占用');
  return {
    ...r,
    chips,
    free,
    matches: eligibleCards(r, criteria()),
    all: all && !r.pending,
    label,
    alert,
    unknown,
  };
}
const expandedMachines = new Set();
const fmt = (value, unit = '') => (value == null ? '—' : value + unit);
const gib = (value) => (value == null ? '—' : (value / 1024).toFixed(1));
function resources(r) {
  const host = r.host || {};
  const used = (v) => (v ? gib(v[0]) + ' / ' + gib(v[1]) + ' GiB' : '—');
  const disk = host.disk;
  const rows = (r.devices || [])
    .map(
      (m, i) =>
        '<tr><th>' +
        i +
        '</th><td>' +
        fmt(m.util, '%') +
        '</td><td>' +
        gib(m.used) +
        ' / ' +
        gib(m.total) +
        '</td><td>' +
        gib(m.free) +
        '</td><td>' +
        fmt(m.watts, ' W') +
        '</td><td>' +
        fmt(m.temp, ' °C') +
        '</td></tr>',
    )
    .join('');
  const id = r.id + '-' + r.ip;
  return (
    '<details class="resource" data-machine="' +
    id +
    '" ' +
    (expandedMachines.has(id) ? 'open' : '') +
    '><summary>CPU ' +
    fmt(host.cpu, '%') +
    '　内存 ' +
    used(host.ram) +
    '　根分区 ' +
    (disk ? used([disk[1], disk[0]]) : '—') +
    '<b>每卡详情</b>' +
    icon('down') +
    '</summary>' +
    (rows
      ? '<table><thead><tr><th>物理卡</th><th>利用率</th><th>显存已用 / 总量 (GiB)</th><th>剩余 GiB</th><th>功耗</th><th>温度</th></tr></thead><tbody>' +
        rows +
        '</tbody></table>'
      : '') +
    '<p>双芯片卡的显存相加，利用率、功耗与温度取已报告的最大值。缺少读数时显示 —。</p></details>'
  );
}
function deviceRow(r) {
  const node = latest.nodes[r.id];
  const index = node.hosts.findIndex((h) => h.ip === r.ip);
  const color =
    r.pending || r.error
      ? 'neutral'
      : r.alert
        ? 'caution'
        : r.all
          ? 'good'
          : r.free
            ? 'some'
            : 'neutral';
  const meters = r.chips
    .map(
      (chip, j) =>
        '<span class="' +
        chipClass[chip] +
        (r.matches.includes(j) && $('filterMatch').checked ? ' matched' : '') +
        '" title="卡 ' +
        j +
        ' · ' +
        chipName[chip] +
        '" aria-label="卡 ' +
        j +
        ' ' +
        chipName[chip] +
        '">' +
        j +
        '</span>',
    )
    .join('');
  const accumulating =
    criteria().minutes > 0 &&
    r.frames?.length &&
    r.frames.at(-1)[0] - r.frames[0][0] < criteria().minutes * 60;
  const info = r.pending
    ? '正在查询…'
    : accumulating
      ? '已采 ' + Math.floor((r.frames.at(-1)[0] - r.frames[0][0]) / 60) + ' 分钟'
      : r.at
        ? clock(r.at)
        : '';
  return (
    '<div class="machine"><button class="address" data-ip="' +
    r.ip +
    '" title="复制 IP · ' +
    r.alias +
    '">' +
    r.ip +
    icon('copy') +
    '</button>' +
    '<span class="poolAlias" title="' +
    esc(r.alias) +
    '">' +
    esc(r.alias === r.ip ? '' : r.alias) +
    '</span>' +
    '<span class="tag ' +
    color +
    '">' +
    esc(r.label) +
    '</span><div class="slots" aria-label="各卡占用">' +
    meters +
    '</div>' +
    '<span class="free">' +
    (!r.pending && r.cards ? r.free + ' / 8' : '—') +
    '</span><time>' +
    info +
    '</time>' +
    (index < 0
      ? ''
      : terminalButton(
          canOpen(node, latest.clock) ? node.hosts[index] : { ...node.hosts[index], ms: null },
          r.id,
          index,
          'SSH',
        )) +
    '</div>' +
    (r.host || r.devices ? resources(r) : '')
  );
}
const blockedReasons = ['认证失败', '主机密钥变化', '未核对密钥'];
let sampleError = '';
function showSampleNote(rows, rule) {
  const note = $('sampleNote');
  const blocked = rows.filter((r) => blockedReasons.includes(r.error)).length;
  const expired = rows.filter((r) => !r.pending && ['已过期', '未采集'].includes(r.error)).length;
  const collecting = rows.filter(
    (r) =>
      !r.pending &&
      !r.error &&
      r.frames?.length &&
      r.frames.at(-1)[0] - r.frames[0][0] < rule.minutes * 60,
  ).length;
  note.replaceChildren();
  function action(label, handler) {
    const button = document.createElement('button');
    button.textContent = label;
    button.onclick = handler;
    note.append(button);
  }
  note.classList.toggle('problem', !!sampleError || !$('hbm').validity.valid);
  if (sampleError) {
    note.append(sampleError);
    action('重新查询', () => loadIdle('view'));
  } else if (!$('hbm').validity.valid) {
    note.append('每卡剩余显存请填写 0 到 1024 之间的整数。');
  } else {
    if (blocked) {
      note.append(blocked + ' 台机器已暂停自动查询。请核对 SSH 登录信息和主机密钥，确认后手动刷新。');
      action('查看处理方法', () =>
        explain(
          '恢复资源查询',
          '认证失败时，请在「管理本机配置」核对用户名、密钥或 SSH 密码。未核对密钥或密钥变化时，先向管理员确认主机指纹，再用本机 OpenSSH 核对连接。修复后点该环境的刷新按钮。',
        ),
      );
    }
    if (expired) note.append(expired + ' 台机器需要重新采集，请点「刷新空闲」。');
    if (collecting)
      note.append(
        collecting +
          ' 台机器的采样时间还不足 ' +
          rule.minutes +
          ' 分钟。' +
          ($('monitor').checked ? '' : '可开启「每分钟采集」或设置后台提醒。'),
      );
  }
  note.hidden = !note.childNodes.length;
}
$('poolFind').oninput = paintIdle;
$('poolResume').onchange = () => {
  $('resumeSSH').checked = $('poolResume').checked;
};
$('resumeSSH').onchange = () => {
  $('poolResume').checked = $('resumeSSH').checked;
};
$('resetFilters').onclick = () => {
  $('poolFind').value = '';
  $('duration').value = '0';
  $('hbm').value = '0';
  $('minCards').value = '1';
  $('filterMatch').checked = false;
  filterFree = false;
  $('only').setAttribute('aria-pressed', 'false');
  paintIdle();
};
function paintIdle() {
  if (!snapshot || !latest) return;
  // A new connection check can invalidate the resource view before its next poll.
  const reachable = latest.nodes.map((n) => new Set(n.hosts.filter((h) => h.ms > 0).map((h) => h.ip)));
  snapshot.rows = snapshot.rows.map((r) => {
    if (r.error || r.pending || !r.at) return r;
    const node = latest.nodes[r.id];
    if (!node?.link || node.busy || !reachable[r.id].has(r.ip))
      return { id: r.id, ip: r.ip, alias: r.alias, error: 'SSH 未就绪' };
    if (latest.clock - r.at >= (snapshot.ttl || 300) || outOfDate(node, latest.clock))
      return { id: r.id, ip: r.ip, alias: r.alias, error: '已过期' };
    return r;
  });
  const query = $('poolFind').value.trim().toLowerCase();
  const signature = JSON.stringify([
    query,
    sampleError,
    $('monitor').checked,
    $('hbm').validity.valid,
    snapshot.rows,
    criteria(),
    $('filterMatch').checked,
    filterFree,
    snapshot.busy,
    latest.nodes.map((n) => [
      n.inventory,
      n.watch,
      n.threshold,
      canOpen(n, latest.clock),
      n.hosts.map((h) => h.ms > 0),
    ]),
  ]);
  if (signature === lastPaint) return;
  lastPaint = signature;
  const rows = snapshot.rows
    .filter(
      (r) =>
        !query ||
        [r.ip, r.alias, latest.nodes[r.id]?.name].some((s) => s?.toLowerCase().includes(query)),
    )
    .map(describe);
  const disabled = !latest.nodes.some((n) => n.inventory !== false);
  $('setupIdle').hidden = !disabled;
  $('filters').hidden = disabled;
  for (const el of document.querySelectorAll(
    '#inventory .key,#inventory footer,#only,#freeStats,#poolSearch',
  ))
    el.hidden = disabled;
  $('scan').disabled = disabled || snapshot.busy;
  if (disabled) {
    $('sampleNote').hidden = true;
    $('freeCount').textContent = '机器空闲';
    $('pools').replaceChildren();
    return;
  }
  const rule = criteria();
  const matchCount = rows.filter((r) => (!filterFree || r.all) && r.matches.length >= rule.count).length;
  $('resetFilters').hidden =
    !query &&
    !filterFree &&
    !$('filterMatch').checked &&
    !rule.minutes &&
    rule.count === 1 &&
    !rule.minimum &&
    $('hbm').validity.valid;
  showSampleNote(rows, rule);
  $('matchCount').textContent = matchCount + ' 台符合';
  const ready = rows.filter((r) => r.all).length;
  const waiting = rows.filter((r) => r.pending).length;
  const unknown = rows.filter((r) => !r.pending && r.unknown).length;
  const available = rows.reduce((k, r) => k + (r.pending ? 0 : r.free), 0);
  $('freeCount').textContent =
    waiting && waiting === rows.length ? '正在读取卡状态' : ready + ' 台整机空闲';
  $('freeStats').textContent = '空闲物理卡 ' + available + ' 张';
  $('progress').textContent = waiting
    ? '采集中 ' + (rows.length - waiting) + ' / ' + rows.length
    : unknown
      ? unknown + ' 台未确认'
      : '物理卡 ID';
  if (sampleError) {
    $('scan').classList.remove('working');
    $('freeCount').textContent = '暂无采集结果';
    $('freeStats').textContent = $('matchCount').textContent = $('progress').textContent = '';
    $('pools').replaceChildren();
    return;
  }
  const html = latest.nodes
    .filter((n) => n.inventory !== false)
    .map(({ name: title, id: i }) => {
      let list = rows.filter((r) => r.id === i);
      if (query && !list.length) return '';
      const groupPending = list.some((r) => r.pending);
      const free = list.filter((r) => r.all).length,
        total = list.length;
      if ($('filterMatch').checked) list = list.filter((r) => r.matches.length >= rule.count);
      const watch = latest.nodes[i].watch;
      if (filterFree) list = list.filter((r) => r.all);
      list.sort((a, b) => Number(b.all) - Number(a.all) || b.free - a.free);
      return (
        '<article><div class="pooltop bar"><h3>' +
        esc(title) +
        '</h3><span>' +
        free +
        ' / ' +
        total +
        ' 空闲</span>' +
        (watch
          ? '<span class="watchRule">提醒中 · ' +
            watch.minutes +
            ' 分钟 · 每卡 ≥ ' +
            watch.minimum +
            ' GiB</span>'
          : '') +
        '<select class="watchCards" aria-label="' +
        esc(title) +
        ' 空闲提醒" data-watch="' +
        i +
        '"><option value="0">空闲提醒 · 关</option>' +
        Array.from(
          { length: 8 },
          (_, k) =>
            '<option value="' +
            (k + 1) +
            '" ' +
            (latest.nodes[i].threshold === k + 1 ? 'selected' : '') +
            '>至少 ' +
            (k + 1) +
            ' 张空闲</option>',
        ).join('') +
        '</select>' +
        '<button class="localRefresh" data-group="' +
        i +
        '" title="只刷新' +
        title +
        '" aria-label="只刷新' +
        title +
        '" ' +
        (snapshot.busy ? 'disabled' : '') +
        '>' +
        icon('refresh') +
        '</button></div>' +
        (list.map(deviceRow).join('') ||
          '<p class="empty">' +
            (groupPending
              ? '等待采集结果'
              : filterFree
                ? '暂无整机空闲的服务器符合条件'
                : '该环境暂无符合条件的机器') +
            '</p>') +
        '</article>'
      );
    })
    .join('');
  const focused = document.activeElement.closest(
    '#pools [data-watch],#pools [data-group],#pools .resource,#pools [data-target]',
  );
  const attr =
    focused &&
    ['data-watch', 'data-group', 'data-machine', 'data-target'].find((k) => focused.hasAttribute(k));
  $('pools').innerHTML =
    html || '<p class="empty">没有匹配的服务器<button data-reset>清除筛选</button></p>';
  if (attr)
    $('pools')
      .querySelector(
        '[' +
          attr +
          '="' +
          CSS.escape(focused.getAttribute(attr)) +
          '"]' +
          (attr === 'data-machine' ? ' summary' : ''),
      )
      ?.focus({ preventScroll: true });
  $('scan').disabled = snapshot.busy;
  $('scan').classList.toggle('working', snapshot.busy);
}
async function loadIdle(mode, id = null) {
  if (stopped || !idleView || document.hidden) return;
  if (idleBusy) {
    if (mode === 'refresh') toast('正在读取资源状态，请稍候');
    return;
  }
  if (!latest) return refresh();
  idleBusy = true;
  clearTimeout(timer);
  try {
    const data = await api('idle', { mode, id });
    if (mode === 'refresh' && !data.busy) toast('暂无可刷新的机器，请检查连接或等上次查询满 60 秒再试');
    sampleError = '';
    snapshot = data;
    if (idleView) paintIdle();
  } catch (e) {
    sampleError = '采集失败，已隐藏上次结果。' + e.message;
    snapshot = { busy: false, rows: [] };
    if (idleView) paintIdle();
  } finally {
    idleBusy = false;
    if (!stopped && idleView && !document.hidden)
      timer = setTimeout(
        () => {
          if (snapshot?.waiting_login && ['view', 'refresh'].includes(mode))
            return loadIdle(mode, id);
          return loadIdle($('monitor').checked && !snapshot?.busy ? 'monitor' : 'poll');
        },
        snapshot?.busy ? 1100 : 15000,
      );
  }
}
function changeView(target) {
  view = target;
  if (target === 'timeline') loadQuality(true);
  idleView = view === 'capacity';
  $('inventory').hidden = !idleView;
  $('connections').hidden = view !== 'network';
  $('history').hidden = view !== 'timeline';
  for (const id of ['capacity', 'network', 'timeline'])
    $(id).setAttribute('aria-pressed', String(id === view));
  $('scan').innerHTML = icon('refresh') + (idleView ? '刷新空闲' : '立即检测');
  $('scan').disabled = idleView
    ? !!snapshot?.busy || !!latest?.nodes.every((n) => n.inventory === false)
    : !!latest?.scanning;
  $('scan').classList.toggle('working', $('scan').disabled);
  clearTimeout(timer);
  if (!idleView) $('monitor').checked = false;
  if (idleView) {
    paintIdle();
    loadIdle('view');
  }
}
for (const id of ['network', 'capacity', 'timeline']) $(id).onclick = () => changeView(id);
$('only').onclick = () => {
  filterFree = !filterFree;
  $('only').setAttribute('aria-pressed', String(filterFree));
  paintIdle();
};

$('pools').onclick = async (e) => {
  if (e.target.closest('[data-reset]')) {
    $('resetFilters').click();
    $('poolFind').focus();
    return;
  }
  const terminal = e.target.closest('[data-terminal]');
  if (terminal) return openTerminal(terminal);
  const local = e.target.closest('[data-group]');
  if (local) return loadIdle('refresh', Number(local.dataset.group));
  const b = e.target.closest('[data-ip]');
  if (!b) return;
  await copy(b.dataset.ip);
};
async function statusTick() {
  clearTimeout(nextState);
  if (stopped || document.hidden) return;
  await refresh();
  nextState = setTimeout(
    statusTick,
    latest?.nodes.some((n) => n.busy || n.otp || n.recheck) || latest?.scanning ? 1800 : 8000,
  );
}
document.addEventListener('visibilitychange', () => {
  clearTimeout(timer);
  clearTimeout(nextState);
  if (!document.hidden) {
    statusTick();
    if (idleView) loadIdle($('monitor').checked ? 'monitor' : 'poll');
  }
});
statusTick();

$('enableIdle').onclick = $('configure').onclick = async () => {
  $('enableIdle').disabled = $('configure').disabled = true;
  $('enableIdle').textContent = $('configure').textContent = '正在打开…';
  try {
    await act('configure', {});
  } finally {
    setTimeout(() => {
      $('enableIdle').disabled = $('configure').disabled = false;
      $('enableIdle').textContent = $('configure').textContent = '管理本机配置';
    }, 1200);
  }
};

$('stop').onclick = async () => {
  if (!confirm('停止当前用户的面板和后台巡检？再次打开桌面快捷方式可恢复。')) return;
  try {
    const result = await api('stop');
    if (!result.ok) return toast(result.message);
    stopped = true;
    updateCountdown(null);
    clearTimeout(timer);
    clearTimeout(nextState);
    sessionStorage.removeItem('access');
    $('pendingCode').hidden = true;
    $('warn').textContent = result.message + '。可以关闭此页。';
    $('warn').hidden = false;
    $('connections').hidden = true;
    document.querySelector('header').hidden = true;
  } catch (e) {
    toast(e.message);
  }
};
let diagnostic = 0,
  series = 0,
  qualityTime = 0;
function explain(title, message) {
  diagnostic++;
  $('noticeTitle').textContent = title;
  $('explain').textContent = message;
  $('notice').showModal();
}
$('dismiss').onclick = () => $('notice').close();
$('pools').onchange = async (e) => {
  const el = e.target;
  if (!el.matches('[data-watch]')) return;
  const id = Number(el.dataset.watch),
    threshold = Number(el.value);
  const previous = latest.nodes[id].threshold || 0;
  if (threshold && !$('hbm').reportValidity()) {
    el.value = previous;
    return;
  }
  const { minutes, minimum } = criteria();
  if (
    threshold &&
    !confirm(
      '允许每 5 分钟通过 SSH 查询「' +
        latest.nodes[id].name +
        '」？关闭网页后仍会检查，找到单机至少 ' +
        threshold +
        ' 张空闲卡，连续 ' +
        minutes +
        ' 分钟每卡剩余至少 ' +
        minimum +
        ' GiB 时通知一次并停止。',
    )
  ) {
    el.value = previous;
    return;
  }
  el.disabled = true;
  await act('alert', { id, threshold, minutes, minimum });
  el.value = latest.nodes[id].threshold || 0;
  el.disabled = false;
};
function localTime(t) {
  return new Date(t * 1000).toLocaleString('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}
$('period').onchange = $('qualityGroup').onchange = () => loadQuality(true);
async function loadQuality(force = false) {
  if (!latest || (!force && Date.now() - qualityTime < 60000)) return;
  qualityTime = Date.now();
  const selection = $('qualityGroup');
  if (!selection.options.length)
    selection.replaceChildren(...latest.nodes.map((n) => new Option(n.name, n.id)));
  const ticket = ++series;
  const id = Number(selection.value),
    days = Number($('period').value);
  $('chart').replaceChildren();
  $('restored').replaceChildren();
  $('detail').textContent = '';
  $('metrics').textContent = '读取中…';
  try {
    const data = await api('quality', { id, days });
    if (ticket !== series) return;
    const rows = data.buckets;
    const total = rows.reduce((a, r) => a + r.count, 0),
      bad = rows.reduce((a, r) => a + r.down, 0);
    $('metrics').textContent = total
      ? '可达率 ' +
        (((total - bad) * 100) / total).toFixed(2) +
        '%　中断 ' +
        data.incidents +
        ' 次　共 ' +
        total +
        ' 轮　·　每格 ' +
        days +
        ' 小时'
      : '暂无记录，首次巡检后开始统计';
    const max = Math.max(1, ...rows.map((r) => r.ms || 0));
    const bars = rows.map((r) => {
      const b = document.createElement('button');
      b.className = r.down ? 'interrupted' : r.count ? 'measured' : 'blank';
      const text =
        localTime(r.at) +
        ' 起　' +
        (r.count
          ? (r.ms === null ? '整组不可达' : '平均 ' + r.ms + ' ms') +
            '　不可达 ' +
            r.down +
            ' / ' +
            r.count +
            ' 轮'
          : '没有样本');
      b.title = text;
      b.setAttribute('aria-label', text);
      b.onclick =
        b.onmouseenter =
        b.onfocus =
          () => {
            $('detail').textContent = text;
          };
      b.innerHTML =
        '<svg viewBox="0 0 10 100" preserveAspectRatio="none"><rect width="10" height="' +
        ((100 * (r.ms || 0)) / max).toFixed(2) +
        '"/></svg>';
      return b;
    });
    $('chart').replaceChildren(...bars);
    $('detail').textContent = '从左到右为 SSH 平均响应时间，红线表示该时段出现过整组不可达。';
    $('restored').textContent =
      data.restored.map(([t, d]) => localTime(t) + ' 恢复，距首次整组不可达 ' + d + ' 秒').join('\n') ||
      '本时段没有恢复记录';
  } catch {
    if (ticket === series) $('metrics').textContent = '读取失败，请检查本机数据目录或稍后重试';
  }
}

$('pools').addEventListener(
  'toggle',
  (e) => {
    const el = e.target;
    if (!el.matches('.resource')) return;
    if (el.open) expandedMachines.add(el.dataset.machine);
    else expandedMachines.delete(el.dataset.machine);
  },
  true,
);
for (const id of ['duration', 'hbm', 'minCards', 'filterMatch']) $(id).oninput = paintIdle;
$('monitor').onchange = () => {
  if ($('monitor').checked) {
    if (!confirm('仅在本页可见时，每分钟通过 SSH 采集一次资源状态。继续吗？'))
      $('monitor').checked = false;
    else loadIdle('monitor');
  }
  paintIdle();
};
