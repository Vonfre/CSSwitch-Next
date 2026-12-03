const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const icon = (name) => `<i data-lucide="${name}"></i>`;
const protocolNames = { anthropic: 'Anthropic Messages', openai: 'OpenAI Chat', responses: 'OpenAI Responses' };
const templates = {
  custom: { name: '', protocol: 'anthropic', base_url: '', model: '' },
  deepseek: { name: 'DeepSeek', protocol: 'anthropic', base_url: 'https://api.deepseek.com/anthropic', model: 'deepseek-v4-pro' },
  qwen: { name: '通义千问', protocol: 'openai', base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus' },
  openrouter: { name: 'OpenRouter', protocol: 'openai', base_url: 'https://openrouter.ai/api/v1', model: '' },
  openai: { name: 'OpenAI', protocol: 'responses', base_url: 'https://api.openai.com/v1', model: '' },
  anthropic: { name: 'Anthropic', protocol: 'anthropic', base_url: 'https://api.anthropic.com', model: '' },
  ollama: { name: 'Ollama', protocol: 'openai', base_url: 'http://127.0.0.1:11434/v1', model: '' },
};
const templateIcons = { custom: 'sliders-horizontal', deepseek: 'sparkles', qwen: 'shapes', openrouter: 'route', openai: 'aperture', anthropic: 'asterisk', ollama: 'hard-drive' };
const state = { config: null, runtime: { proxy: 'amber', sandbox: 'amber' }, view: null, selected: null,
  draft: null, dirty: false, search: '', filter: 'all', sort: 'active', busy: false, logs: { proxy: '', sandbox: '', team: '' }, logTab: 'proxy', verified: {}, diagnostics: null, catalogs: {}, catalogAttempts: new Set(), preset: 'custom', modelTarget: null, catalogRequest: 0, catalogBusy: false, testing: null, draftTest: null };
const native = () => Boolean(window.__TAURI__?.core?.invoke);
const icons = () => {
  if (!window.lucide) return;
  const pending = document.querySelectorAll('i[data-lucide]');
  if (!pending.length) return;
  pending.forEach(node => node.setAttribute('data-csswitch-icon', node.dataset.lucide));
  window.lucide.createIcons({ nameAttr: 'data-csswitch-icon' });
  document.querySelectorAll('svg[data-csswitch-icon]').forEach(node => node.removeAttribute('data-csswitch-icon'));
};
const fmt = (n) => new Intl.NumberFormat('zh-CN').format(n || 0);

async function call(command, args = {}) {
  if (!native()) throw new Error('请在 CSSwitch Next 桌面应用中执行此操作。');
  const result = await window.__TAURI__.core.invoke(command, args);
  if ((command === 'team_manage' && args.operation === 'archive_import') ||
      (command === 'subscription_manage' && ['switch', 'recover', 'sync_login', 'pause_switch'].includes(args.operation))) {
    invalidateCatalog('sessions');
  }
  if (['one_click_login', 'stop_all'].includes(command)) {
    invalidateCatalog('mcp');
    invalidateCatalog('skills');
  }
  return result;
}

let noticeTimer;
function notice(message, error = false) {
  clearTimeout(noticeTimer);
  const node = $('#notice');
  node.replaceChildren();
  const text = document.createElement('span'); text.textContent = String(message); node.append(text);
  if (message) {
    const dismiss = document.createElement('button'); dismiss.className = 'icon-btn';
    dismiss.setAttribute('aria-label', '关闭提示'); dismiss.innerHTML = icon('x');
    dismiss.onclick = () => notice(''); node.append(dismiss);
    if (!error) noticeTimer = setTimeout(() => { node.hidden = true; }, 5000);
  }
  node.classList.toggle('error', error);
  node.hidden = !message;
  const editorNotice = $('#editorNotice');
  if (editorNotice) { editorNotice.textContent = error ? String(message) : ''; editorNotice.hidden = !error || !message; }
  icons();
}

async function confirmAction(title, body) {
  const dialog = $('#confirmDialog');
  $('#confirmTitle').textContent = title;
  $('#confirmBody').textContent = body;
  dialog.returnValue = 'cancel';
  dialog.showModal();
  return new Promise((resolve) => dialog.addEventListener('close', () => resolve(dialog.returnValue === 'confirm'), { once: true }));
}

async function action(fn) {
  if (state.busy) return;
  state.busy = true;
  document.body.classList.add('busy');
  $('#content').setAttribute('aria-busy', 'true');
  $('#content').inert = true;
  $('#refreshBtn').classList.add('spin');
  try {
    const pending = fn();
    if ($('#providerDialog').open) $('#editor').inert = true;
    await pending;
  } catch (e) { notice(String(e.message || e), true); }
  finally {
    state.busy = false;
    $('#refreshBtn').classList.toggle('spin', viewLoading);
    document.body.classList.remove('busy');
    $('#content').setAttribute('aria-busy', String(viewLoading));
    $('#content').inert = false;
    $('#editor').inert = false;
  }
}

async function loadConfig() {
  state.config = await call('get_config');
  if (!state.selected) state.selected = state.config.provider;
}

let runtimeRequest = null;
function refreshRuntime(fresh = false) {
  if (!native()) return Promise.resolve();
  // Mutations require a probe started after the operation, not a pending old snapshot.
  if (fresh && runtimeRequest) return runtimeRequest.catch(() => {}).then(() => refreshRuntime());
  // Share slow probes so timer ticks never accumulate subprocesses.
  if (runtimeRequest) return runtimeRequest;
  runtimeRequest = (async () => {
    const previous = state.runtime;
    state.runtime = { ...await call('status') };
    if (state.view === 'workbench') {
      if (previous.proxy !== state.runtime.proxy || previous.sandbox !== state.runtime.sandbox) renderRuntime();
      if (previous.proxy !== state.runtime.proxy) renderList();
    }
  })().finally(() => { runtimeRequest = null; });
  return runtimeRequest;
}

function active() { return state.config?.connections.find((p) => p.id === state.config.provider); }
function selected() { return state.draft || state.config?.connections.find((p) => p.id === state.selected); }
function readDraft() {
  const form = $('#connectionForm');
  if (!form) return null;
  const data = Object.fromEntries(new FormData(form));
  return { ...data, family_mappings: readFamilyMappings(), model_mappings: selected()?.model_mappings || {},
    test_model: '', id: state.selected, max_tokens: Number(data.max_tokens), key: data.key || null };
}

function host(url) { try { return new URL(url).host; } catch { return url || ''; } }
function mark(p) {
  const match = Object.entries(templates).find(([id, t]) => id !== 'custom' && host(t.base_url) === host(p.base_url));
  return `<span class="provider-mark ${esc(p.protocol)}">${icon(templateIcons[match?.[0] || 'custom'])}</span>`;
}
function testSignature(input) {
  return JSON.stringify([input.protocol, input.base_url.trim().replace(/\/+$/, ''), input.model, input.quality_model || '', input.quality_protocol || '', input.family_mappings || {}, input.model_mappings || {}, input.test_model || '', input.test_role || 'default', Number(input.max_tokens)]);
}

function renderRuntime() {
  const box = $('#runtimeSection');
  if (!box || !state.config) return;
  const p = active();
  const running = state.runtime.sandbox === 'green';
  const gateway = state.runtime.proxy === 'green';
  const verify = state.verified[p?.id];
  box.innerHTML = `<div class="runtime"><div class="runtime-identity"><span class="science-mark">${icon('flask-conical')}</span><div><div class="runtime-title">Claude Science <span class="badge ${running && gateway ? 'active' : ''}">${running && gateway ? '运行中' : running ? '网关已停止' : '未启动'}</span></div><div class="runtime-sub"><strong>${esc(p?.name || '未选择提供商')}</strong><span>${esc(p?.model || '未选择模型')}</span></div></div></div><div class="actions"><button class="btn primary" id="startBtn">${icon(running && gateway ? 'external-link' : 'play')}${running && gateway ? '打开 Science' : '一键开始'}</button><button class="btn stop-btn" id="stopBtn" title="停止网关与 Science">停止服务</button></div></div>
    <div class="health"><span><span class="dot ${gateway ? 'green' : ''}"></span>网关 ${gateway ? '就绪' : '未启动'}</span><span><span class="dot ${running ? 'green' : ''}"></span>Science ${running ? '就绪' : '未启动'}</span><span><span class="dot ${verify ? verify.ok ? 'green' : 'red' : ''}"></span>模型 ${verify ? verify.ok ? '测试通过' : '测试失败' : '未测试'}</span><span class="history-label">${icon('folder-open')}官方对话目录</span></div>`;
  $('#stopBtn').disabled = !gateway && !running;
  $('#startBtn').disabled = !p || !p.has_key;
  if (!p) $('#startBtn').title = '请先添加并选择提供商';
  $('#startBtn').onclick = () => action(async () => {
    if (state.dirty) { notice('连接有未保存的修改，请先保存。', true); return; }
    if (native() && !running && !await confirmAction('启动第三方 Science？', '将使用原有对话记录并重启本机 Science 服务。第三方模式免登录。请先结束研究任务，并关闭原来的 Science 窗口。')) return;
    notice(running && gateway ? '正在打开 Science…' : '正在启动本地网关与 Claude Science…');
    await launchScience(running && gateway);
  });
  $('#stopBtn').onclick = () => action(async () => {
    if (!await confirmAction('停止 Science？', '正在运行的研究任务会中断，对话记录保留。')) return;
    await call('stop_all'); notice('网关与共享 Science 已停止。'); await refreshRuntime(true);
  });
  icons();
}


function download(name, data, type) {
  const url = URL.createObjectURL(new Blob([data], { type }));
  const a = document.createElement('a'); a.href = url; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function renderLogs() {
  $('#content').innerHTML = `<div class="log-toolbar"><div class="segmented" role="group" aria-label="日志来源"><button data-log="proxy" class="${state.logTab === 'proxy' ? 'active' : ''}">本地网关</button><button data-log="sandbox" class="${state.logTab === 'sandbox' ? 'active' : ''}">Science</button><button data-log="team" class="${state.logTab === 'team' ? 'active' : ''}">团队 SFTP</button></div><div class="actions"><button class="icon-btn" id="downloadLogs" title="下载当前日志" aria-label="下载当前日志">${icon('download')}</button><button class="btn" id="folderBtn">${icon('folder-open')}打开日志目录</button></div></div><pre id="logText"></pre>`;
  $('#logText').textContent = (state.logTab === 'team' ? teamLogText(state.logs.team) : state.logs[state.logTab]) || (viewLoading && !viewLoadedAt.has('logs') ? '正在载入日志…' : '暂无日志。');
  document.querySelectorAll('[data-log]').forEach((b) => { b.onclick = () => { state.logTab = b.dataset.log; renderLogs(); }; });
  $('#folderBtn').onclick = () => action(() => call('open_logs'));
  $('#downloadLogs').disabled = !state.logs[state.logTab];
  $('#downloadLogs').onclick = () => download(`csswitch-${state.logTab}.log`, state.logs[state.logTab], 'text/plain');
  icons();
}


let viewRequest = 0;
let viewLoading = false;
const viewReads = new Map();
const viewLoadedAt = new Map();
// These three lists scan local history, skill directories or the Science connector catalog.
const catalogViews = new Set(['sessions', 'skills', 'mcp']);
const catalogFreshMs = 30_000;
let workspaceGeneration = 0;

function invalidateCatalog(view) {
  if (viewLoadedAt.has(view)) viewLoadedAt.set(view, -Infinity);
  const read = viewReads.get(view);
  if (read) read.generation = null;
}

function loadView(view, refresh = false) {
  let key = view;
  if (view === 'team') key = refresh ? 'team-check' : 'team-status';
  if (view === 'environment') key = `environment-${environmentState.entry}`;
  const previous = viewReads.get(key);
  if (previous?.generation === workspaceGeneration) return previous.promise;
  const generation = workspaceGeneration;
  const entry = { generation, promise:null };
  viewReads.set(key, entry);
  entry.promise = (async () => {
    // A scan from the other workspace must finish before this one updates shared state.
    if (previous) await previous.promise.catch(() => {});
    if (generation !== workspaceGeneration) return;
    if (view === 'subscriptions') await loadSubscriptions();
    else if (view === 'environment') await loadEnvironment(refresh);
    else if (['mcp', 'skills', 'sessions', 'team'].includes(view)) await ({ mcp: loadMcp, skills: loadSkills, sessions: loadSessions, team: loadTeam })[view](refresh);
    else if (native()) {
      if (view === 'workbench' && refresh) { await loadConfig(); await refreshRuntime(true); }
      if (view === 'logs') state.logs = await call('read_logs');
      if (view === 'settings') await loadDiagnostics();
    }
    if (generation === workspaceGeneration && entry.generation === generation && viewReads.get(key) === entry) {
      const failed = (view === 'mcp' && mcpState.error) || (view === 'sessions' && sessionsState.error) ||
        (view === 'skills' && (skillsState.error || agentLibrary.error));
      viewLoadedAt.set(view, failed ? -Infinity : Date.now());
    }
  })().finally(() => { if (viewReads.get(key) === entry) viewReads.delete(key); });
  return entry.promise;
}

function paintView(view) {
  const render = { workbench: renderWorkbench, subscriptions: renderSubscriptions, environment: renderEnvironment,
    mcp: renderMcp, skills: renderSkills, sessions: renderSessions, team: renderTeam, logs: renderLogs, settings: renderSettings };
  // Searches are usable while the list refreshes. Keep the caret when replacing its rows.
  const input = document.activeElement;
  const search = input?.matches('#content input[type="search"]') ? { id:input.id, start:input.selectionStart, end:input.selectionEnd } : null;
  render[view]();
  const next = search && document.getElementById(search.id);
  if (next) { next.focus({ preventScroll:true }); next.setSelectionRange(search.start, search.end); }
}

async function readView(view, refresh = false) {
  const request = ++viewRequest;
  const content = $('#content');
  const loadedAt = viewLoadedAt.get(view);
  const fresh = !refresh && catalogViews.has(view) && loadedAt !== undefined && Date.now() - loadedAt < catalogFreshMs;
  const ready = loadedAt !== undefined || ['settings', 'environment', 'workbench', 'sessions', 'logs'].includes(view);
  viewLoading = !fresh;
  content.setAttribute('aria-busy', String(viewLoading));
  $('#refreshBtn').classList.toggle('spin', viewLoading);
  if (!refresh) {
    if (ready) paintView(view);
    else content.innerHTML = `<div class="view-placeholder" role="status" aria-label="正在载入${esc(pages[view][0])}"><span></span><span></span><span></span></div>`;
  }
  if (fresh) return;
  const oldSubscriptions = subscriptions;
  const oldTeam = view === 'team' && !teamWorking() && JSON.stringify([teamState.connection, teamState.error]);
  try {
    await loadView(view, refresh);
    if (request !== viewRequest || state.view !== view) return;
    if (view === 'settings') renderSettingsDiagnostics();
    else if (view === 'logs' && $('#logText')) {
      $('#logText').textContent = (state.logTab === 'team' ? teamLogText(state.logs.team) : state.logs[state.logTab]) || '暂无日志。';
      $('#downloadLogs').disabled = !state.logs[state.logTab];
    } else if (view !== 'workbench' || refresh) {
      const unchangedAccounts = !refresh && ready && view === 'subscriptions' && JSON.stringify(oldSubscriptions) === JSON.stringify(subscriptions);
      const unchangedTeam = !refresh && ready && view === 'team' && oldTeam === JSON.stringify([teamState.connection, teamState.error]);
      if (!unchangedAccounts && !unchangedTeam) paintView(view);
    }
    if (view === 'subscriptions') { if (refresh) refreshSubscriptionUsage(); else initializeSubscriptionUsage(); }
  } catch (e) {
    if (request === viewRequest && state.view === view) {
      if (!ready) content.innerHTML = '<div class="empty">读取失败，请点击刷新重试。</div>';
      notice(String(e.message || e), true);
    }
  } finally {
    if (request === viewRequest) {
      viewLoading = false;
      content.setAttribute('aria-busy', String(state.busy));
      $('#refreshBtn').classList.toggle('spin', state.busy);
    }
  }
}

bindNavigation();
$('#launchDiagnostics').onclick = () => showView('settings');
$('#launchLogs').onclick = () => showView('logs');
const compactSidebar = matchMedia('(min-width: 681px) and (max-width: 959px)');
function applySidebarMode() {
  const preference = localStorage.getItem('csswitch-sidebar');
  const collapsed = preference ? preference === 'collapsed' : compactSidebar.matches;
  document.documentElement.dataset.sidebar = collapsed ? 'collapsed' : 'expanded';
  const label = collapsed ? '展开导航' : '收起导航';
  const toggle = $('#sidebarToggle');
  toggle.setAttribute('aria-label', label);
  toggle.title = label;
  toggle.setAttribute('aria-expanded', String(!collapsed));
}
applySidebarMode();
compactSidebar.addEventListener('change', applySidebarMode);
$('#sidebarToggle').onclick = () => {
  const value = document.documentElement.dataset.sidebar === 'collapsed' ? 'expanded' : 'collapsed';
  localStorage.setItem('csswitch-sidebar', value);
  applySidebarMode();
};
$('#themeBtn').onclick = () => {
  const theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  localStorage.setItem('csswitch-theme', theme); applyTheme(theme);
};
applyTheme();
applyFont();
$('#workspaceDialog').oncancel = e => { if (state.busy) e.preventDefault(); };
$('#workspaceDialog').onclose = () => { if (!$('#workspaceDialog').open) $('#workspaceDialog').innerHTML = ''; };
$('#quitBtn').onclick = () => action(() => call('quit_app'));
$('#refreshBtn').onclick = async () => {
  if (state.busy || viewLoading || !state.config) return;
  if (state.dirty) { notice('请先保存连接配置，再刷新。', true); return; }
  await readView(state.view, true);
};

async function init() {
  icons();
  try {
    if (native()) await loadConfig();
    else {
      $('#previewLabel').hidden = false;
      state.config = { provider: '', mode: 'proxy', proxy_port: 18992, sandbox_port: 8991, connections: [] };
      state.selected = '';
    }
    const landing = modeHome();
    const ready = enterView(landing);
    if (native() && state.config.mode !== 'official') refreshRuntime().catch(() => {});
    initUpdater();
    await ready;
  } catch (e) { $('#content').innerHTML = '<div class="empty">无法读取配置，请检查本地配置文件。</div>'; notice(String(e), true); }
}
init();
setInterval(() => {
  if (native() && !state.busy && !viewLoading && state.config?.mode !== 'official' && state.view === 'workbench' && !document.hidden) refreshRuntime().catch(() => {});
}, 8000);
