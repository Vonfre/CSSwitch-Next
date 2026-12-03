const workspaces = {
  official: { title: '官方账号', home: 'subscriptions' },
  proxy: { title: '第三方 API', home: 'workbench' },
};

const pages = {
  subscriptions: ['订阅账号', '管理 Claude 登录账号与订阅。'],
  workbench: ['提供商', '选择 Science 使用的 API 连接与模型。'],
  mcp: ['MCP 管理', '配置第三方 Science 使用的工具连接器。'],
  sessions: ['本机会话', '浏览本机 Science 项目和对话记录。'],
  team: ['团队会话库', '通过 SFTP 共享项目、浏览版本和导入会话。'],
  skills: ['Skills 管理', '浏览、安装和管理本机技能。'],
  environment: ['环境检测', '查看网络出口与本机连接状态。'],
  logs: ['运行日志', '查看本机网关、Science 和团队同步日志。'],
  settings: ['设置', '管理界面偏好、文件打开方式与 SSH 审批。'],
};

function currentMode() {
  return state.config?.mode === 'official' ? 'official' : 'proxy';
}

function modeHome() {
  return workspaces[currentMode()].home;
}

function paintNavigation() {
  const mode = currentMode();
  document.body.dataset.mode = mode;
  document.body.dataset.view = state.view;
  $('#modeSection').textContent = workspaces[mode].title;
  document.querySelectorAll('button[data-mode]').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.mode === mode));
  });
  document.querySelectorAll('.nav-item').forEach(button => {
    button.hidden = Boolean(button.dataset.scope && button.dataset.scope !== mode);
    const selected = button.dataset.view === state.view;
    button.classList.toggle('active', selected);
    if (selected) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  const [title, description] = pages[state.view];
  $('#pageTitle').textContent = title;
  const activeIcon = document.querySelector('.nav-item[aria-current="page"] [data-lucide]');
  if (activeIcon) $('#pageGlyph').replaceChildren(activeIcon.cloneNode(true));
  $('#pageDescription').textContent = description;
  $('#officialBtn').hidden = state.view !== 'subscriptions';
  $('#officialBtn').title = state.config?.science_local_files ? '在应用内打开官方 Science，单击生成的文件即可用默认应用打开' : '打开官方 Claude Science';
}

async function enterView(view) {
  closeHelp();
  notice('');
  sessionsState.selected = null;
  teamState.browser = null;
  state.view = view;
  $('#main-content').scrollTop = 0;
  document.body.classList.remove('session-detail');
  paintNavigation();
  syncEnvironmentWorkspace();
  $('#launchHelp').hidden = true;
  await readView(view);
  updateTeamProgress();
}

async function discardDraft() {
  if (!state.dirty) return true;
  if (!await confirmAction('放弃未保存的修改？', '离开后将丢弃当前连接表单的修改。')) return false;
  state.dirty = false;
  state.draft = null;
  state.selected = state.config.provider;
  return true;
}

async function showView(view) {
  if (state.busy || !state.config || state.view === view) return;
  const link = document.querySelector(`.nav-item[data-view="${view}"]`);
  if (!link || link.hidden || !await discardDraft()) return;
  await enterView(view);
}

async function switchWorkspace(mode) {
  if (state.busy || !state.config || !workspaces[mode] || mode === currentMode()) return;
  let changed = false;
  await action(async () => {
    if (!await discardDraft()) return;
    if (native()) {
      if (mode === 'official') {
        await refreshRuntime(true);
        if ((state.runtime.sandbox === 'green' || state.runtime.proxy === 'green') &&
            !await confirmAction('切换到官方账号？', '切换会停止当前第三方 Science 服务与网关。请先结束正在运行的研究任务。')) return;
      }
      await call('set_mode', { mode });
    }
    state.config.mode = mode;
    changed = true;
  });
  if (!changed) return;
  workspaceGeneration++;
  viewLoadedAt.clear();
  const ready = enterView(modeHome());
  if (mode === 'proxy' && native()) refreshRuntime(true).catch(e => notice(String(e.message || e), true));
  await ready;
}

function bindNavigation() {
  document.querySelectorAll('.nav-item[data-view]').forEach(button => {
    button.onclick = () => showView(button.dataset.view);
  });
  document.querySelectorAll('button[data-mode]').forEach(button => {
    button.onclick = () => switchWorkspace(button.dataset.mode);
  });
  $('#officialBtn').onclick = () => action(async () => {
    const message = await call('open_official');
    notice(typeof message === 'string' && message ? message : '已打开官方 Claude Science。');
  });
}
