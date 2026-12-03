let subscriptions = null;
let subscriptionRead = 0;
let reconnectFeedback = '';
let connectingHot = false;
let subscriptionUsage = {};
let subscriptionUsageLoading = false;
let subscriptionUsageTarget = null;
let subscriptionUsageStarted = false;

// Adapted from CC Switch quotaRules.ts (MIT, Jason Young, 2025).
// See assets/cc-switch-LICENSE.txt and docs/THIRD_PARTY.md.
function quotaCountdown(resetsAt, now = Date.now()) {
  if (!resetsAt) return null;
  const diffMs = resetsAt * 1000 - now;
  if (!Number.isFinite(diffMs) || diffMs <= 0) return null;
  const hours = Math.floor(diffMs / 3600000);
  const minutes = Math.floor((diffMs % 3600000) / 60000);
  if (hours > 24) return `${Math.floor(hours / 24)}d${hours % 24}h`;
  if (hours > 0) return `${hours}h${minutes}m`;
  return `${minutes}m`;
}
function quotaBarPercent(value) {
  return Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : 100;
}
function quotaRelativeTime(timestamp, now = Date.now()) {
  const diff = Math.floor((now - timestamp * 1000) / 1000);
  if (diff < 60) return '刚刚';
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
  return `${Math.floor(diff / 86400)} 天前`;
}

function subscriptionQuotaMarkup(id) {
  const usage = subscriptionUsage[id];
  const stale = usage?.stale || usage?.status !== 'ok';
  const windows = usage?.windows?.length ? usage.windows : [{ key: 'five_hour', label: '5 小时' }, { key: 'seven_day', label: '一周' }];
  const rows = windows.map(w => {
    // Use stable keys so older cached readings also get unambiguous labels.
    const label = ({ five_hour: '5 小时', seven_day: '每周总额度',
      seven_day_fable: 'Fable 每周额度', seven_day_opus: 'Opus 每周额度',
      seven_day_sonnet: 'Sonnet 每周额度' })[w.key] || w.label;
    const scope = w.key === 'seven_day' ? '官方返回的整体周额度' :
      w.key.startsWith('seven_day_') ? '官方单独返回的模型专属周额度' : '官方返回的 5 小时额度';
    const known = Number.isFinite(w.remaining_percent);
    const remaining = known ? quotaBarPercent(w.remaining_percent) : null;
    const countdown = quotaCountdown(w.resets_at);
    const resetText = countdown ? `${countdown} 后重置` : w.resets_at ? '已到重置时间，等待更新' : '重置时间未提供';
    return `<div class="subscription-quota-window ${stale ? 'is-stale' : ''}" title="${esc(resetText)}">
      <span class="subscription-quota-label" title="${esc(label)} · ${esc(scope)}">${esc(label)}</span>
      ${known ? `<progress max="100" value="${remaining}" aria-label="${esc(label)}剩余额度" class="${remaining < 20 ? 'is-low' : ''}"></progress>` : '<div class="subscription-quota-track"></div>'}
      <strong class="subscription-quota-value">${known ? `${remaining.toLocaleString('zh-CN', { maximumFractionDigits: 1 })}% 剩余` : '暂无数据'}</strong>
      <span class="subscription-quota-reset" aria-label="${esc(resetText)}">${icon('clock-3')}${countdown || '—'}<span class="sr-only">后重置</span></span></div>`;
  }).join('');
  const loading = subscriptionUsageLoading && (!subscriptionUsageTarget || subscriptionUsageTarget === id);
  const updated = usage?.fetched_at ? quotaRelativeTime(usage.fetched_at) : '未更新';
  const account = subscriptions?.accounts.find(a => a.id === id);
  const reauthorize = ['auth_required', 'credentials_unavailable'].includes(usage?.status) ? '<button class="btn subscription-quota-login" data-subscription-reauthorize>重新授权</button>' : '';
  return `<div class="subscription-quota-windows">${rows}</div><div class="subscription-quota-refresh"><time>${loading ? '更新中…' : esc(updated)}</time><button class="icon-btn ${loading ? 'is-loading' : ''}" data-quota-refresh="${esc(id)}" aria-label="刷新 ${esc(account?.user || id)} 的额度" ${subscriptionUsageLoading ? 'disabled' : ''}>${icon('refresh-cw')}</button></div>
    <div class="subscription-quota-status" role="status">${esc(usage?.message || '')}${stale && usage?.fetched_at ? '<span>上次读数</span>' : ''}${reauthorize}</div>`;
}

function updateSubscriptionQuotas() {
  if (state.view !== 'subscriptions') return;
  document.querySelectorAll('[data-subscription-quota]').forEach(el => {
    el.innerHTML = subscriptionQuotaMarkup(el.dataset.subscriptionQuota);
  });
  document.querySelectorAll('[data-subscription-reauthorize]').forEach(el => { el.onclick = () => subscriptionAction('login'); });
  document.querySelectorAll('[data-quota-refresh]').forEach(el => { el.onclick = () => refreshSubscriptionUsage(el.dataset.quotaRefresh); });
  icons();
  const refresh = $('#subscriptionUsageRefresh');
  if (refresh) { refresh.disabled = subscriptionUsageLoading; refresh.textContent = subscriptionUsageLoading ? '查询中…' : '刷新额度'; }
}

async function refreshSubscriptionUsage(id = null) {
  if (subscriptionUsageLoading || state.busy || !subscriptions?.accounts.length) return;
  subscriptionUsageLoading = true;
  subscriptionUsageTarget = id;
  updateSubscriptionQuotas();
  try {
    const result = await call('subscription_manage', { operation: 'usage', params: id ? { id, force: true } : { force: true } });
    if (!result.accounts || Array.isArray(result.accounts)) throw new Error('额度查询暂不可用，请稍后刷新。');
    subscriptionUsage = result.accounts;
  } catch (_) {
    for (const a of subscriptions.accounts.filter(a => !id || a.id === id)) subscriptionUsage[a.id] = { ...subscriptionUsage[a.id], status: 'unavailable', stale: true, message: '额度查询暂不可用，请稍后刷新。' };
  } finally {
    subscriptionUsageLoading = false;
    subscriptionUsageTarget = null;
    updateSubscriptionQuotas();
  }
}

// Update the displayed time locally; this timer never queries the service.
setInterval(() => { if (!document.hidden) updateSubscriptionQuotas(); }, 30000);

async function initializeSubscriptionUsage() {
  if (!native() || subscriptionUsageStarted) return;
  subscriptionUsageStarted = true;
  try {
    if (!subscriptions) await loadSubscriptions();
    await refreshSubscriptionUsage();
  } catch (_) { /* Manual refresh remains available if startup was offline. */ }
}

function closeSubscriptionMenus(except = null) {
  document.querySelectorAll('.subscription-account-menu[open]').forEach(menu => {
    if (menu !== except) menu.open = false;
  });
}

function subscriptionCooling(account) {
  return account.cooldown_until > Date.now() / 1000;
}
document.addEventListener('pointerdown', event => {
  closeSubscriptionMenus(event.target.closest('.subscription-account-menu'));
});
document.addEventListener('focusin', event => {
  closeSubscriptionMenus(event.target.closest('.subscription-account-menu'));
});
document.addEventListener('keydown', event => {
  const menu = document.querySelector('.subscription-account-menu[open]');
  if (event.key === 'Escape' && menu) {
    event.preventDefault();
    menu.open = false;
    menu.querySelector('summary').focus();
  }
});

async function loadSubscriptions() {
  if (!native()) { subscriptions = null; return; }
  const request = ++subscriptionRead;
  const result = await call('subscription_manage', { operation: 'status' });
  if (!Array.isArray(result?.accounts)) throw new Error('无法读取官方账号列表。');
  if (request === subscriptionRead) subscriptions = result;
}

async function subscriptionAction(operation, params = {}) {
  await action(async () => {
    const result = await call('subscription_manage', { operation, params });
    notice(result.message || '操作已完成。');
    await loadSubscriptions();
    renderSubscriptions();
  });
}

async function deleteSubscription(account) {
  if (state.busy) return;
  if (!await confirmAction('删除订阅账号？', `将删除 ${account.user} 在 CSSwitch 中的账号记录和登录缓存，再次使用需重新授权。Science 项目、会话和历史备份保留，不会取消官方订阅。`)) return;
  await subscriptionAction('delete', { id: account.id });
}

function bindScienceOpenOptions() {
  const card = document.querySelector('.subscription-science-main');
  if (!card || !state.config?.science_local_files) return;
  const menu = document.createElement('details');
  menu.className = 'subscription-account-menu';
  menu.innerHTML = `<summary aria-label="更多打开方式" title="更多打开方式">${icon('ellipsis')}</summary>
    <div class="subscription-menu-items">
      <button type="button" class="science-browser">${icon('external-link')}在浏览器打开 Science</button>
      <button type="button" class="science-file-link">${icon('file-symlink')}打开文件链接</button>
    </div>`;
  card.append(menu);
  menu.querySelector('.science-browser').onclick = () => {
    menu.open = false;
    action(async () => notice(await call('open_official_browser')));
  };
  menu.querySelector('.science-file-link').onclick = () => {
    menu.open = false;
    const dialog = $('#workspaceDialog');
    dialog.innerHTML = `<form id="scienceFileLinkForm">
      <div class="dialog-heading"><h2 id="workspaceTitle">打开 Science 文件链接</h2></div>
      <div class="reader-body"><div class="field"><label for="scienceFileLink">文件链接</label>
        <input id="scienceFileLink" type="url" required autofocus maxlength="2048" autocomplete="off" spellcheck="false" aria-describedby="scienceFileHint">
        <p class="subtle" id="scienceFileHint">在 Science 中右键点击生成的文件，选择 Copy link，然后将链接粘贴到这里。</p></div>
        <p class="err" id="scienceFileError" role="alert" hidden></p></div>
      <div class="dialog-actions"><button class="btn" type="button" id="cancelScienceFile">取消</button>
        <button class="btn primary" type="submit">用默认应用打开</button></div></form>`;
    const form = dialog.querySelector('form');
    const input = form.querySelector('input');
    const cancel = $('#cancelScienceFile');
    const errorBox = $('#scienceFileError');
    const submit = form.querySelector('[type="submit"]');
    cancel.onclick = () => dialog.close();
    form.onsubmit = async event => {
      event.preventDefault();
      if (submit.disabled) return;
      submit.disabled = true;
      errorBox.hidden = true;
      try {
        const result = await call('subscription_manage', { operation: 'open_file_link', params: { link: input.value.trim() } });
        if (dialog.open && form.isConnected) dialog.close();
        notice(result.message);
      } catch (error) {
        if (form.isConnected && dialog.open) {
          errorBox.textContent = String(error.message || error);
          errorBox.hidden = false;
        }
      } finally {
        submit.disabled = false;
      }
    };
    dialog.addEventListener('close', () => { input.value = ''; }, { once: true });
    dialog.showModal();
  };
}

function renderSubscriptions() {
  if (!subscriptions) {
    $('#content').innerHTML = '<div class="empty">请在桌面应用中登录并管理官方账号。</div>';
    return;
  }
  const s = subscriptions;
  if (s.hot_mode) return renderHotSubscriptions(s);
  const native = s.native || {};
  const nativeMode = !!native.enabled;
  const current = s.accounts.find(a => a.id === native.account_id);
  const running = !!s.science.running;
  const authenticated = running && native.authenticated !== false;
  const issue = native.last_switch?.phase && !['complete', 'rolled_back'].includes(native.last_switch.phase);
  const planName = value => ({ pro: 'Pro', max: 'Max', team: 'Team', enterprise: 'Enterprise' }[value] || value || '订阅');
  const accountRow = a => {
    const selected = a.id === native.account_id;
    const label = selected ? (authenticated ? 'Science 已登录' : running ? '登录已失效，请重新授权' : 'Science 已配置') : a.lapsed ? '需要重新登录' : '可切换';
    const deleteReason = issue ? '请先恢复未完成的账号切换，再删除。' : selected ? '请先切换到其他账号，再删除当前 Science 账号。' : '删除账号';
    return `<article class="subscription-account ${selected ? 'is-current' : ''}">
      <div class="subscription-avatar" aria-hidden="true">${esc((a.user || '?').slice(0, 1).toUpperCase())}</div>
      <div class="subscription-account-info"><div class="subscription-account-name"><strong title="${esc(a.user)}">${esc(a.user)}</strong><span class="subscription-plan">${esc(planName(a.plan))}</span></div>
        <div class="subscription-account-meta"><span class="subscription-account-state ${selected ? 'is-current' : ''} ${a.lapsed ? 'is-error' : ''}">${icon(a.lapsed ? 'circle-alert' : selected ? 'circle-check' : 'circle')}${label}</span>${subscriptionCooling(a) ? '<span>冷却中</span>' : ''}</div>${pauseSwitchButton(a, s)}
      </div><div class="subscription-quota" data-subscription-quota="${esc(a.id)}">${subscriptionQuotaMarkup(a.id)}</div>
      <div class="subscription-account-actions"><button class="btn subscription-account-action" ${a.lapsed || (selected && running && !authenticated) ? 'data-subscription-login' : `data-subscription-id="${esc(a.id)}"`} ${selected && authenticated || issue ? 'disabled' : ''}>${icon(selected && authenticated ? 'check' : a.lapsed ? 'log-in' : 'arrow-right-left')}${a.lapsed || (selected && running && !authenticated) ? '重新登录' : selected && authenticated ? '已登录' : '切换登录'}</button>
      <span title="${deleteReason}"><button class="btn subscription-account-action subscription-account-delete" data-subscription-delete="${esc(a.id)}" aria-label="删除账号 ${esc(a.user)}" ${selected || issue ? 'disabled' : ''}>${icon('trash-2')}删除</button></span></div>
    </article>`;
  };
  $('#content').innerHTML = `<section class="subscription-panel subscription-compact" aria-label="订阅账号管理">
    <section class="subscription-card" aria-labelledby="subscriptionClaudeTitle">
      <header class="subscription-card-header"><div class="subscription-provider"><span class="subscription-provider-mark" aria-hidden="true">${icon('sparkles')}</span><div><div class="subscription-title-line"><h2 id="subscriptionClaudeTitle">Claude</h2><span class="subscription-label">官方订阅</span></div><p>切换 Science 真实登录，保留本地项目与会话。</p></div></div><button class="btn primary" id="subscriptionLogin">${icon('plus')}添加账号</button></header>
      ${s.login && s.login.status !== 'success' ? `<div class="subscription-login-status ${s.login.status === 'error' ? 'is-error' : ''}" role="status">${icon(s.login.status === 'error' ? 'circle-alert' : 'clock-3')}<div><strong>${s.login.status === 'error' ? '上次登录未完成' : '等待官方授权'}</strong><p>${esc(s.login.message)}</p></div></div>` : ''}
      <div class="subscription-list-label"><span>账号 <span class="subscription-count">${s.accounts.length}</span> · 订阅额度</span><span>${s.accounts.length} 个已保存 <button class="btn" id="subscriptionUsageRefresh" ${subscriptionUsageLoading || !s.accounts.length ? 'disabled' : ''}>${subscriptionUsageLoading ? '查询中…' : '刷新额度'}</button></span></div>
      <p class="subscription-quota-note">启动时更新 · 点击刷新查看最新额度</p>
      <div class="subscription-accounts">${s.accounts.map(accountRow).join('') || `<div class="subscription-empty"><span class="subscription-empty-icon">${icon('user-round-plus')}</span><strong>尚未登录 Claude 订阅账号</strong><p>添加你的 Pro、Max 或 Team 账号，即可在这里管理。</p></div>`}</div>
      <footer class="subscription-policy"><div class="subscription-policy-info"><span class="subscription-policy-icon">${icon('arrow-right-left')}</span><div><div class="subscription-policy-title"><strong>切换方式</strong><span class="subscription-mode">原生登录</span></div><p>切换会短暂重启 Science。当前对话会中断，完成后在原会话点击 Resume。</p></div></div></footer>
    </section>
    <section class="subscription-card subscription-science" aria-labelledby="subscriptionScienceTitle">
      <div class="subscription-science-main"><span class="subscription-science-mark" aria-hidden="true">${icon('flask-conical')}</span><div class="subscription-science-info"><div class="subscription-title-line"><h2 id="subscriptionScienceTitle">Claude Science</h2><span class="subscription-connection ${running ? 'is-connected' : ''}"><span class="dot ${running ? 'green' : 'amber'}"></span>${running ? '运行中' : s.installed ? '未启动' : '未安装'}</span></div><p>${nativeMode ? '使用所选账号的真实官方登录，模型请求直接访问官方服务。' : '添加官方订阅账号后，可切换 Science 原生登录。'}</p></div></div>
      <div class="subscription-routing" aria-label="Science 实际登录">
        <div><span>${running ? '当前登录' : '已配置账号'}</span><strong>${esc(current?.user || '尚未识别到已添加的账号')}</strong></div>
        <div><span>会话接续</span><strong>${issue ? '切换未完成，需恢复' : native.last_switch?.phase === 'complete' ? (native.last_switch.history_shared ? '账号共用一份本地会话' : native.last_switch.history_transferred === false ? '旧版切换未共享会话，请重新切换' : '本地会话已保留') : '共享会话，切换前保存登录'}</strong>${native.last_switch?.phase === 'complete' ? `<time>${esc(new Date(native.last_switch.at * 1000).toLocaleString('zh-CN'))}</time>` : ''}</div>
        <p>${issue ? `原数据已保留。备份目录：${esc(native.backup_dir || '订阅目录 native/backups')}` : native.initial_login_required ? '请先在官方 Science 完成一次登录并打开原会话，然后在这里添加订阅账号、切换登录。现有对话不会被清空。' : !native.last_switch?.history_shared && native.last_switch?.history_transferred === false ? '上次为旧版切换，未共享会话。使用修复版再次切换后，会合并并校验两侧历史。' : '保留原会话 ID、历史消息和工具结果。Resume 由你在 Science 中触发，避免自动重跑计算。'}</p>${issue ? '<button class="btn" id="subscriptionRecover">恢复原账号</button>' : ''}
        ${s.data_dir ? `<div><span>本机对话目录</span><strong style="overflow-wrap:anywhere">${esc(s.data_dir)}</strong><span>${s.history_found ? '已发现本地会话库' : '尚未发现会话库，请在 Science 中确认数据目录'}</span></div>` : ''}
      </div>
      <div class="subscription-service-bar"><span><span class="dot ${nativeMode ? 'green' : 'amber'}"></span>${nativeMode ? 'Science 管理登录凭据' : '等待配置原生订阅'}</span><span>${nativeMode ? '订阅网关不参与推理' : '点击账号的「切换登录」完成配置'}</span></div>
    </section>
    <details class="subscription-help"><summary>${icon('circle-help')}切换与 Resume 说明${icon('chevron-down')}</summary><div><p>账号共用一份本地会话。首次加入已有独立历史的账号时合并、校验并保留旧目录；之后切换只交接同一份工作区、保存登录，不再重复克隆会话。原有项目和环境路径继续可用。启动后同时核对 Science 的登录状态及官方账号接口；失效授权不会显示为切换成功。</p><p>支持本机 Science ${esc(native.supported_versions || '0.1.72')}，切换前还会检查实际凭据和数据格式。Resume 保留对话上下文；内存中的 Python/R 对象、仍运行的本地进程、远程任务或账号专属云端资源能否恢复，取决于 Science 自身能力。</p></div></details>
  </section>`;
  bindScienceOpenOptions();
  $('#subscriptionLogin').onclick = () => subscriptionAction('login');
  if (s.hot_supported !== false && s.accounts.length >= 2) {
    const panel = document.createElement('div');
    panel.className = 'subscription-policy';
    panel.innerHTML = '<div><strong>免重启推理切换</strong><p>首次接入重启一次，之后在同一对话中切换推理账号；额度不足时可自动接管。Science 自身登录身份保持不变。</p></div><button class="btn primary" id="subscriptionHotEnable">启用免重启切换</button>';
    $('#subscriptionClaudeTitle').closest('section').append(panel);
    $('#subscriptionHotEnable').onclick = () => subscriptionAction('hot_enable');
  }
  $('#subscriptionUsageRefresh').onclick = () => refreshSubscriptionUsage();
  if ($('#subscriptionRecover')) $('#subscriptionRecover').onclick = () => subscriptionAction('recover');
  document.querySelectorAll('[data-subscription-id]').forEach(b => {
    b.onclick = () => subscriptionAction('switch', { id: b.dataset.subscriptionId });
  });
  document.querySelectorAll('[data-subscription-login]').forEach(b => {
    b.onclick = () => subscriptionAction('login');
  });
  document.querySelectorAll('[data-subscription-delete]').forEach(b => {
    b.onclick = () => deleteSubscription(s.accounts.find(a => a.id === b.dataset.subscriptionDelete));
  });
  bindPauseSwitchButtons();
  updateSubscriptionQuotas();
  icons();
}

async function syncScienceLogin(id) {
  const account = subscriptions?.accounts.find(a => a.id === id);
  if (!account || state.busy) return;
  if (!await confirmAction('同步 Science 登录邮箱？', `将真实登录切换为 ${account.user}，Science 需要重启一次，完成后保留免重启推理切换。账号共用本地项目与会话；首次合入独立历史会保留旧目录。有任务运行时不会执行。`)) return;
  await subscriptionAction('sync_login', { id });
}

async function pauseAndSwitch(id) {
  const account = subscriptions?.accounts.find(a => a.id === id);
  if (!account || account.lapsed || state.busy) return;
  const cooling = subscriptionCooling(account) ? '所选账号正在冷却。有可用备用账号时会自动使用备用账号，冷却结束后恢复优先。' : '';
  if (!await confirmAction('暂停并切换账号？', `暂停正在进行的 Science 会话及其子任务，保留已保存的消息，并将 ${account.user} 设为优先账号。${cooling}正在运行的工具可能被中断；尚未接入时会重启 Science 一次。已有暂停状态会保留，完成后在原会话点击 Resume，不会自动重发请求。`)) return;
  await subscriptionAction('pause_switch', { id });
}

function pauseSwitchButton(account, status) {
  if (status.hot_supported === false || status.accounts.length < 2) return '';
  return `<button class="btn subscription-pause-switch" data-pause-switch="${esc(account.id)}" aria-label="暂停并切换到 ${esc(account.user)}" ${account.lapsed ? 'disabled' : ''}>${icon('pause')}暂停并切换</button>`;
}

function bindPauseSwitchButtons() {
  document.querySelectorAll('[data-pause-switch]').forEach(button => {
    button.onclick = () => pauseAndSwitch(button.dataset.pauseSwitch);
  });
}

function hotConnected(s) {
  return !!(s?.science?.running && s.connected && s.gateway);
}

async function reconnectHot(s) {
  if (state.busy || connectingHot) return;
  const restart = !!(s.science.running && !s.connected);
  if (restart && !await confirmAction('重启 Science 并连接订阅路由？',
    '当前 Science 进程尚未接入订阅网关。连接需要重启 Science 一次。正在运行的会话须先完成或暂停，项目和历史会话会保留。')) return;
  await action(async () => {
    connectingHot = true;
    reconnectFeedback = '';
    renderSubscriptions();
    let error = '';
    try {
      await call('subscription_manage', { operation: 'hot_enable', params: { restart_running: restart } });
    } catch (e) {
      error = String(e?.message || e);
    }
    try {
      await loadSubscriptions();
      if (!error && (!hotConnected(subscriptions) || subscriptions.gateway_needs_update)) {
        error = '尚未确认路由连接或网关更新。请检查 Science 窗口后重试。';
      }
    } catch (_) {
      if (!error) error = '暂时无法核验连接状态，请刷新后查看。';
    } finally {
      connectingHot = false;
      reconnectFeedback = error;
      if (state.view === 'subscriptions') {
        renderSubscriptions();
        notice(error || '已连接免重启模式，下一次回复将使用订阅路由。', !!error);
      }
    }
  });
}

function renderHotSubscriptions(s) {
  const nativeAccount = s.accounts.find(a => a.id === s.native?.account_id);
  const next = s.next_account_id === undefined ? s.accounts.find(a => a.current) : s.accounts.find(a => a.id === s.next_account_id);
  const preferred = s.mode === 'auto' ? (s.preferred_id === undefined ? s.accounts.find(a => a.current)?.id : s.preferred_id) : null;
  const last = s.accounts.find(a => a.id === s.last_inference?.account_id);
  const preferredAccount = s.accounts.find(a => a.id === preferred);
  const loginDiffers = preferredAccount && preferredAccount.id !== nativeAccount?.id;
  const connected = hotConnected(s);
  const updateGateway = connected && s.gateway_needs_update;
  const reason = updateGateway ? '订阅网关需要更新。当前回复完成后即可更新，Science 无需重启。' :
    !s.science.running ? 'Science 未运行。连接后将启动 Science 并接入订阅网关。' :
    s.connected ? 'Science 已配置订阅路由。连接后将恢复本机订阅网关，当前 Science 进程会继续运行。' :
    '当前 Science 进程尚未接入订阅网关。连接时需要重启 Science 一次。';
  $('#content').innerHTML = `<section class="subscription-panel subscription-compact" aria-label="订阅账号管理">
    <section class="subscription-card">
      <header class="subscription-card-header"><div class="subscription-provider"><span class="subscription-provider-mark">${icon('sparkles')}</span><div class="subscription-title-line"><h2>Claude</h2><span class="subscription-label" title="更换使用的订阅账号，无需重启 Science">切换无需重启</span></div></div><button class="btn" id="subscriptionLogin">${icon('plus')}添加账号</button></header>
      ${s.login && s.login.status !== 'success' ? `<div class="subscription-login-status ${s.login.status === 'error' ? 'is-error' : ''}" role="status"><div><strong>${s.login.status === 'error' ? '上次登录未完成' : '等待官方授权'}</strong><p>${esc(s.login.message)}</p></div></div>` : ''}
      <div class="subscription-list-label"><span>订阅额度 · ${s.accounts.length} 个账号</span><button class="btn" id="subscriptionUsageRefresh">刷新额度</button></div>
      <p class="subscription-quota-note">启动时更新 · 点击刷新查看最新额度</p>
      <div class="subscription-accounts">${s.accounts.map(a => `<article class="subscription-account ${a.current ? 'is-current' : ''}">
        <div class="subscription-avatar" aria-hidden="true">${esc(a.user.slice(0,1).toUpperCase())}</div>
        <div class="subscription-account-info"><div class="subscription-account-name"><strong title="${esc(a.user)}">${esc(a.user)}</strong></div>
          <div class="subscription-account-meta"><span class="subscription-plan">${esc(({pro:'Pro',max:'Max',team:'Team'})[a.plan] || a.plan || '订阅')}</span><span>${a.lapsed ? '需要重新授权' : '已保存'}${subscriptionCooling(a) ? ' · 冷却中' : ''}</span></div>${pauseSwitchButton(a, s)}</div>
        <div class="subscription-quota" data-subscription-quota="${esc(a.id)}">${subscriptionQuotaMarkup(a.id)}</div>
        <div class="subscription-row-controls"><label class="subscription-priority-control"><span>优先消耗</span><button type="button" class="switch" role="switch" aria-checked="${a.id === preferred}" aria-label="优先消耗 ${esc(a.user)}" data-hot-priority="${esc(a.id)}" ${!connected || (a.lapsed && a.id !== preferred) ? 'disabled' : ''}><span></span></button></label>
        <details class="subscription-account-menu"><summary aria-label="管理账号 ${esc(a.user)}" title="管理账号">${icon('ellipsis')}</summary><div class="subscription-menu-items" aria-label="账号操作">
          <button type="button" data-subscription-login>${icon('key-round')}重新授权</button>
          <button type="button" class="is-danger" data-subscription-delete="${esc(a.id)}" ${a.id === s.native?.account_id ? 'disabled' : ''} title="${a.id === s.native?.account_id ? '请先同步登录到其他账号，再删除此账号' : '移除保存的账号'}">${icon('trash-2')}删除账号</button>
        </div></details></div>
      </article>`).join('')}</div>
    </section>
    <section class="subscription-card subscription-science"><div class="subscription-science-main"><span class="subscription-science-mark">${icon('flask-conical')}</span><div class="subscription-science-info"><h2>Claude Science</h2><p>同一窗口、同一对话，保留当前工作区。</p></div></div>
      <div class="subscription-routing"><div><span>路由连接</span><strong>${connected ? '已连接 · 切换无需重启' : '尚未连接，请恢复接入'}</strong></div>
      <div><span>${connected ? '下一次回复使用' : '恢复连接后使用'}</span><strong>${esc(next?.user || (s.has_legacy_candidates ? '下一次请求核对旧冷却账号的额度' : '暂无可用账号'))}</strong></div>
      <div><span>最近回复使用</span><strong>${esc(last?.user || '暂无回复记录')}</strong>${s.last_inference?.completed_at ? `<time>${new Date(s.last_inference.completed_at*1000).toLocaleTimeString('zh-CN')}</time>` : ''}</div>
      <div class="subscription-login-identity"><span>Science 登录邮箱</span><strong>${esc(nativeAccount?.user || '未识别')}</strong>${preferredAccount ? (loginDiffers ? '<span class="subscription-label">与优先账号不同</span>' : '<span class="subscription-label">与优先账号一致</span>') : ''}</div>
      <p>${loginDiffers ? '优先消耗决定回复使用哪个账号的额度。Science 的登录邮箱不会自动改变；同步邮箱需要重启一次。' : preferredAccount ? '登录邮箱与优先账号一致。使用备用账号时，可在「最近回复使用」查看。' : '可在账号旁开启优先消耗。更改使用的额度不会自动更改 Science 登录邮箱。'}</p>
      ${loginDiffers ? `<button class="btn" id="subscriptionSyncLogin" ${!connected ? 'disabled' : ''}>${icon('arrow-right-left')}同步 Science 登录为 ${esc(preferredAccount.user)}</button>` : ''}
      ${s.mode !== 'auto' ? `<button type="button" class="btn" id="subscriptionHotAuto" ${!connected ? 'disabled' : ''}>开启自动切换</button>` : ''}</div>
      ${!connected || updateGateway ? `<div class="subscription-reconnect"><div><p>${esc(reason)}</p>
        ${reconnectFeedback ? `<p class="is-error" role="alert">${esc(reconnectFeedback)}</p>` : ''}</div>
        <button type="button" class="btn primary" id="subscriptionHotReconnect" ${connectingHot ? 'disabled' : ''}>${icon('plug')}${connectingHot ? '正在连接…' : updateGateway ? '更新订阅网关' : '连接免重启模式'}</button></div>` : ''}
      <details class="subscription-help"><summary>接入方式</summary><p>首次接入需要重启一次。之后可在同一对话中切换推理账号；单独恢复网关可沿用当前 Science 进程。额度耗尽或回复卡住时，可在备用账号旁点击「暂停并切换」，然后回原会话 Resume。恢复官方直连需要重启一次。</p><button class="btn" id="subscriptionHotDisable">恢复官方直连</button></details>
    </section></section>`;
  bindScienceOpenOptions();
  $('#subscriptionLogin').onclick = () => subscriptionAction('login');
  $('#subscriptionUsageRefresh').onclick = () => refreshSubscriptionUsage();
  if ($('#subscriptionHotAuto')) $('#subscriptionHotAuto').onclick = () => subscriptionAction('auto');
  if ($('#subscriptionSyncLogin')) $('#subscriptionSyncLogin').onclick = () => syncScienceLogin(preferred);
  document.querySelectorAll('[data-hot-priority]').forEach(b => { b.onclick = () => subscriptionAction('priority', { id: b.dataset.hotPriority, enabled: b.getAttribute('aria-checked') !== 'true' }); });
  document.querySelectorAll('[data-subscription-login]').forEach(b => { b.onclick = () => subscriptionAction('login'); });
  document.querySelectorAll('[data-subscription-delete]').forEach(b => { b.onclick = () => deleteSubscription(s.accounts.find(a => a.id === b.dataset.subscriptionDelete)); });
  document.querySelectorAll('.subscription-account-menu').forEach(menu => { menu.addEventListener('toggle', () => { if (menu.open) closeSubscriptionMenus(menu); }); menu.addEventListener('click', event => { if (event.target.closest('button:not(:disabled)')) menu.open = false; }); });
  $('#subscriptionHotDisable').onclick = () => subscriptionAction('hot_disable');
  if ($('#subscriptionHotReconnect')) $('#subscriptionHotReconnect').onclick = () => reconnectHot(s);
  bindPauseSwitchButtons();
  updateSubscriptionQuotas(); icons();
}

let hotStatusLoading = false;
setInterval(async () => {
  if (!subscriptions?.hot_mode || state.view !== 'subscriptions' || document.hidden || state.busy || hotStatusLoading || document.querySelector('.subscription-account-menu[open]')) return;
  hotStatusLoading = true;
  try {
    const previous = JSON.stringify(subscriptions);
    await loadSubscriptions();
    if (state.view === 'subscriptions' && !state.busy && previous !== JSON.stringify(subscriptions)) renderSubscriptions();
  } catch (_) {} finally { hotStatusLoading = false; }
}, 5000);
