const teamState = { data: null, error: '', pending: null, busy: false, progress: '', result: '', lastArchive: '', lastTitle: '', connection: null, draft: null, serverOpen: false, trashOpen: false, task: null, events: null, branchViews: {}, browser: null, readingFiles: false };
const teamCall = (operation, params = {}) => call('team_manage', { operation, params });
const teamVisible = () => state.view === 'team';
const teamConnected = () => Boolean(teamState.connection?.connected);
const teamWorking = () => teamState.busy || Boolean(teamState.pending) || teamState.readingFiles;
const teamDate = value => new Date(value).toLocaleString('zh-CN');
const teamBytes = value => value >= 1024 ** 3 ? (value / 1024 ** 3).toFixed(2) + ' GiB' : value >= 1024 ** 2 ? (value / 1024 ** 2).toFixed(1) + ' MiB' : Math.ceil(value / 1024) + ' KiB';
const teamOperationNames = {publish:'上传会话包',download:'下载会话包',compare:'比较版本',check:'检查团队版本',project_trash:'移出团队库',project_restore:'恢复共享项目',cache_prune:'清理本机下载',archive_export:'导出完整项目',archive_trial:'校验会话包',archive_import:'导入 Science',archive_projects:'读取本机项目',connection_connect:'连接服务器',connection_save:'保存服务器配置',connection_disconnect:'断开连接'};

async function ensureTeamEvents() {
  if (teamState.events) return teamState.events;
  if (!window.__TAURI__?.event?.listen) return;
  teamState.events = Promise.all([
    window.__TAURI__.event.listen('team-transfer', event => {
      const data = event.payload || {};
      if (!teamState.task || teamState.task.status !== 'running') return;
      if (data.operation && data.operation !== teamState.task.operation) return;
      teamState.progress = String(data.message || '正在处理…');
      Object.assign(teamState.task, {message:teamState.progress, percent:null, completed:null, total:null, unit:'bytes'}, data);
      updateTeamProgress();
    }),
    window.__TAURI__.event.listen('team-log', event => {
      state.logs.team = ((state.logs.team || '') + String(event.payload?.line || '')).slice(-24000);
      if (state.view === 'logs' && state.logTab === 'team') updateTeamLogText();
    })
  ]).catch(() => { teamState.events = null; });
  return teamState.events;
}

function startTeamTask(operation) {
  teamState.progress = '正在准备…';
  teamState.task = {operation, message:teamState.progress, percent:null, started:Date.now(), status:'running'};
  const banner = $('#teamTransferBanner');
  if (banner) banner.innerHTML = operation === 'check' ? '' : teamProgressPanel('teamGlobalProgress');
  updateTeamProgress();
}
function finishTeamTask(error = null) {
  if (!teamState.task) return;
  Object.assign(teamState.task, {status:error?'error':'complete', ended:Date.now(), percent:error?null:100,
    message:error?String(error.message||error):'操作完成', completed:null, total:null});
  teamState.progress = teamState.task.message;
  updateTeamProgress();
}
function teamProgressPanel(id) {
  return `<section class="team-progress-panel" data-team-progress aria-label="传输进度"><div class="team-progress-heading"><strong data-team-task>任务进度</strong><span data-team-percent></span></div><progress max="100" aria-label="当前阶段进度"></progress><p id="${id}" data-team-message role="status">${esc(teamState.progress)}</p><div class="team-progress-footer"><small data-team-measure></small><button type="button" class="btn quiet" data-team-logs>查看运行日志</button></div></section>`;
}
function updateTeamProgress() {
  const task = teamState.task, banner = $('#teamTransferBanner');
  const checking = task?.operation === 'check';
  if (banner) banner.hidden = !task || checking || task.status === 'complete' || (teamVisible() && !$('#workspaceDialog')?.open);
  for (const panel of document.querySelectorAll('[data-team-progress]')) {
    panel.hidden = !task || task.status === 'complete' || (checking && !(teamVisible() && panel.closest('.team-library')));
    if (panel.hidden) continue;
    panel.dataset.status = task.status;
    panel.querySelector('[data-team-task]').textContent = teamOperationNames[task.operation] || '任务进度';
    panel.querySelector('[data-team-message]').textContent = task.message;
    const percent = Number.isFinite(task.percent) ? Math.max(0, Math.min(100, task.percent)) : null;
    const bar = panel.querySelector('progress');
    bar.hidden = task.status !== 'running';
    if (percent === null) bar.removeAttribute('value'); else bar.value = percent;
    panel.querySelector('[data-team-percent]').textContent = task.status === 'error' ? '失败' : task.status === 'complete' ? '完成' : percent === null ? '处理中' : `当前阶段 ${Math.floor(percent)}%`;
    const elapsed = Math.max(0, Math.floor(((task.ended || Date.now()) - task.started) / 1000));
    let measure = `已用时 ${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2,'0')}`;
    if (Number.isFinite(task.total) && task.total > 0) {
      const format = n => task.unit === 'records' ? fmt(n)+' 条' : teamBytes(n);
      measure += ' · ' + (Number.isFinite(task.completed) ? format(task.completed)+' / ' : '总量 ') + format(task.total);
    }
    panel.querySelector('[data-team-measure]').textContent = measure;
    panel.querySelector('[data-team-logs]').onclick = async () => {
      if ($('#workspaceDialog')?.open) $('#workspaceDialog').close();
      state.logTab='team'; await showView('logs');
    };
  }
}
// Only the elapsed-time display ticks; this timer never reads the server.
setInterval(() => { if (teamState.task?.status === 'running') updateTeamProgress(); }, 1000);

function bindTeamDialog(dialog) {
  const form = dialog.querySelector('form');
  if (!form || form.querySelector('[data-team-background]')) return;
  const button = document.createElement('button'); button.type='button'; button.className='btn';
  button.textContent='后台继续'; button.dataset.teamBackground=''; button.hidden=true;
  button.onclick=()=>{ dialog.close(); updateTeamProgress(); };
  form.querySelector('.dialog-actions').prepend(button);
}
function teamFormBusy(form, busy) {
  for (const node of form.querySelectorAll('input,select,textarea,button')) {
    if (node.hasAttribute('data-team-background') || node.hasAttribute('data-team-logs')) continue;
    if (busy) { node.dataset.teamDisabled=String(node.disabled); node.disabled=true; }
    else { node.disabled=node.dataset.teamDisabled==='true'; delete node.dataset.teamDisabled; }
  }
  const background = form.querySelector('[data-team-background]');
  if (background) background.hidden=!busy;
}
function closeTeamForm(form) {
  const dialog=$('#workspaceDialog'); if (dialog.contains(form)) dialog.close();
}
function teamFormError(form, selector, error) {
  const node=form.querySelector(selector); node.hidden=false; node.textContent=String(error.message||error);
  const dialog=$('#workspaceDialog');
  if (!dialog.open || !dialog.contains(form)) notice(node.textContent,true);
}
function acknowledgeTeamDownload(project, revision) {
  const p=teamState.data?.projects.find(p=>p.id===project); if (!p) return;
  p.acquired=[...new Set([...(p.acquired || (p.has_update?[]:p.heads)),revision])];
  p.has_update=p.heads.some(head=>!p.acquired.includes(head));
  for (const branch of p.branches || []) branch.has_update=branch.heads.some(head=>!p.acquired.includes(head));
  teamIndicators();
}
function teamBranches(project) {
  return project?.branches || [{name:'main', heads:project?.heads || [], has_update:project?.has_update || false}];
}
function rememberTeamPublication(manifest, params) {
  if (!teamState.data) return;
  let p=teamState.data.projects.find(p=>p.id===params.project);
  if (!p && manifest) { p={id:params.project,revisions:[],heads:[]}; teamState.data.projects.unshift(p); }
  if (p) {
    if (manifest) {
      p.branches=teamBranches(p);
      const name=manifest.branch || 'main';
      let branch=p.branches.find(b=>b.name===name);
      if (!branch) {branch={name,heads:[],has_update:false};p.branches.push(branch);}
      branch.heads=[...branch.heads.filter(h=>!manifest.parents.includes(h)),manifest.revision];
      p.revisions.unshift(manifest); p.heads=p.branches.flatMap(b=>b.heads); p.title=manifest.title;
      p.diverged=p.branches.some(b=>b.heads.length>1);
      acknowledgeTeamDownload(p.id,manifest.revision);
    } else { acknowledgeTeamDownload(p.id,(params.expected_heads || [])[0]); }
  }
  teamState.data.author=params.author; teamIndicators();
}

function teamLogText(text) { return String(text || '').replace(/^\[(\d{13})\]/gm, (_, stamp) => '['+teamDate(Number(stamp))+']'); }
function updateTeamLogText() {
  const node=$('#logText'); if (!node) return;
  const atEnd=node.scrollHeight-node.scrollTop-node.clientHeight<60;
  node.textContent=teamLogText(state.logs.team)||'暂无日志。';
  if (atEnd) node.scrollTop=node.scrollHeight;
  if ($('#downloadLogs')) $('#downloadLogs').disabled=!state.logs.team;
}

function teamIndicators() {
  const badge = $('#teamBadge');
  if (!badge) return;
  const projects = teamState.data?.projects || [], count = projects.filter(p => p.has_update).length;
  badge.hidden = !teamState.error && (!teamConnected() || !count);
  badge.textContent = teamState.error ? '团队连接失败' : `团队更新 · ${count}`;
  badge.onclick = () => showView('team');
}

async function loadTeam(refresh = false) {
  if (!native()) { teamState.error = '请在桌面 App 中使用团队 SFTP 连接。'; return; }
  if (refresh && teamState.browser && teamConnected()) { requestTeamFiles(teamState.browser); return; }
  if (teamState.busy || teamState.readingFiles) return;
  try {
    // Visiting the page reads only local connection status. A remote check is explicit.
    if (!refresh || !teamState.connection || teamState.pending) {
      teamState.pending ??= teamCall('connection_status').catch(e => { teamState.connection = null; throw e; })
        .finally(() => { teamState.pending = null; });
      teamState.connection = await teamState.pending;
      if (!teamConnected()) teamState.error = teamState.connection.error || '';
    }
    if (!refresh || !teamConnected() || teamState.busy) return;
    const data = await teamOperation('check', {});
    teamState.data = data; teamState.error = '';
    for (const p of data.projects) {
      if (!teamBranches(p).some(b => b.name === teamState.branchViews[p.id])) delete teamState.branchViews[p.id];
    }
  } catch (e) {
    teamState.error = String(e.message || e);
  } finally {
    teamIndicators();
    if (refresh && teamVisible()) renderTeam();
  }
}

async function teamOperation(operation, params) {
  if (teamWorking()) throw new Error('团队存储正在工作，请稍后重试。');
  teamState.busy = true;
  await ensureTeamEvents(); startTeamTask(operation);
  if (teamVisible()) renderTeam();
  try { const result = await teamCall(operation, params); finishTeamTask(); return result; }
  catch (e) {
    finishTeamTask(e);
    if (!operation.startsWith('archive_') && operation !== 'cache_prune') {
      try { teamState.connection = await teamCall('connection_status'); } catch { teamState.connection = null; }
      if (!teamConnected()) teamState.error = String(e.message || e);
    }
    throw e;
  }
  finally { teamState.busy = false; }
}

function teamTarget() {
  const config = teamState.connection?.config || {};
  return config.hostname ? config.hostname + (config.port ? ':' + config.port : '') : '';
}

function teamServerPanel() {
  const connection = teamState.connection, config = teamState.draft || connection?.config || {};
  const connected = teamConnected();
  const status = connected ? '已连接' : connection?.status === 'unverified' ? '待重新验证' : connection?.configured ? '未连接 · 配置已保存' : '尚未配置服务器';
  const user = connection?.config?.username;
  const target = (user ? user+'@' : '') + teamTarget();
  return `<section class="team-server" aria-label="服务器连接"><details id="teamServerSettings" ${!connected||teamState.serverOpen?'open':''}><summary><strong>团队服务器</strong><span id="teamConnectionStatus" class="badge ${connected?'active':''}" role="status">${status}</span><span class="team-server-target" title="${esc(target)}">${esc(target)}</span><span class="team-server-toggle">服务器设置 ${icon('chevron-down')}</span></summary>
    <div class="team-server-info"><p class="subtle">共享目录：SFTP · ${esc(connection?.config?.remote_root || "未设置")}</p><p class="subtle">${connection?.last_connected_at?'上次登录验证成功：'+esc(teamDate(connection.last_connected_at)):'填写服务器信息并连接后，才读取团队会话。'}${connection?.status==='unverified'?'。应用已重启，请重新连接。':''}</p></div>
    <form id="teamConnectionForm"><fieldset ${teamWorking()?'disabled':''}><div class="team-server-fields">
      <div class="field"><label for="teamHostname">SSH 主机或别名</label><input id="teamHostname" required autocomplete="off" value="${esc(config.hostname||'')}" placeholder="例如 team-server" /></div>
      <div class="field"><label for="teamRemoteRoot">共享目录</label><input id="teamRemoteRoot" required autocomplete="off" value="${esc(config.remote_root||'')}" placeholder="例如 /srv/team-library" /></div>
      <div class="field"><label for="teamUsername">SSH 用户名</label><input id="teamUsername" autocomplete="username" value="${esc(config.username||'')}" placeholder="留空沿用 SSH 配置" /></div>
      <div class="field"><label for="teamPort">SSH 端口</label><input id="teamPort" type="number" min="1" max="65535" value="${esc(config.port||'')}" placeholder="留空沿用 SSH 配置，默认 22" /></div>
      <div class="field"><label for="teamIdentity">私钥文件路径</label><input id="teamIdentity" autocomplete="off" value="${esc(config.identity_file||'')}" placeholder="留空使用 SSH 配置 / agent" /></div>
    </div><p class="subtle">保存配置后可单独验证连接。使用系统密钥 / SSH agent 认证，不保存密码或复制私钥。主机公钥需已在系统中验证。</p>
    <div class="actions">${connected?'<button type="button" class="btn" id="teamDisconnect">断开连接</button>':''}<button type="submit" value="save" class="btn" id="teamSaveConnection">保存配置</button><button type="submit" value="connect" class="btn primary" id="teamConnect">${connected?'保存并重新连接':'保存并连接'}</button></div></fieldset></form></details></section>`;
}

function bindTeamServer() {
  const form = $('#teamConnectionForm'), details = $('#teamServerSettings');
  details.ontoggle = () => { if (details.isConnected) teamState.serverOpen = details.open; };
  const config = () => ({
    hostname: $('#teamHostname').value.trim(), remote_root: $('#teamRemoteRoot').value.trim(),
    username: $('#teamUsername').value.trim(), port: $('#teamPort').value.trim(),
    identity_file: $('#teamIdentity').value.trim(),
  });
  form.oninput = () => { teamState.draft = config(); };
  form.onsubmit = async event => {
    event.preventDefault();
    const operation = event.submitter?.value === 'save' ? 'connection_save' : 'connection_connect';
    const draft = config(); teamState.draft = draft;
    try {
      teamState.data = null; teamState.result = ''; teamState.error = '';
      teamState.connection = await teamOperation(operation, {config:draft});
      teamState.draft = null; teamState.error = ''; teamState.serverOpen = !teamConnected();
      if (teamConnected()) await loadTeam(true);
    } catch (e) { teamState.error = String(e.message || e); }
    finally { teamIndicators(); if (teamVisible()) renderTeam(); }
  };
  if ($('#teamDisconnect')) $('#teamDisconnect').onclick = async () => {
    try {
      teamState.connection = await teamOperation('connection_disconnect', {});
      teamState.data = null; teamState.result = ''; teamState.error = ''; teamState.serverOpen = true;
    } catch (e) { teamState.error = String(e.message || e); }
    finally { teamIndicators(); if (teamVisible()) renderTeam(); }
  };
}

const TEAM_FILE_PAGE = 100;

// The native bridge serializes team operations. Keep only the newest pending navigation;
// an older response (including one arriving after Back) must never replace the current page.
async function requestTeamFiles(view, changes = {}) {
  if (view !== teamState.browser || !teamConnected()) return;
  Object.assign(view, changes, {page:null, error:''});
  view.request = {project:view.project, revision:view.revision, query:view.query, offset:view.offset,
    ...(view.query ? {} : {directory:view.directory})};
  if (teamState.readingFiles) { if (teamVisible()) renderTeam(); return; }
  teamState.readingFiles = true;
  try {
    while (teamState.browser === view && view.request && teamConnected()) {
      const request = view.request;
      if (teamVisible()) renderTeam();
      try {
        const page = await teamCall('files', request);
        if (teamState.browser !== view || view.request !== request) continue;
        if (!Array.isArray(page?.files) || !Number.isSafeInteger(page.total) || page.total < 0 ||
            !Number.isSafeInteger(page.offset) || page.offset < 0 || page.files.length > TEAM_FILE_PAGE ||
            page.files.some(f=>typeof f?.path !== 'string' || !Number.isSafeInteger(f.bytes) || f.bytes < 0)) throw new Error('服务器返回的文件目录无效。');
        view.page = page; view.offset = page.offset;
      } catch (e) {
        try { teamState.connection = await teamCall('connection_status'); } catch { teamState.connection = null; }
        if (!teamConnected()) teamState.error = String(e.message || e);
        if (view.request !== request) continue;
        view.error = String(e.message || e);
      }
      view.request = null;
    }
  } finally {
    teamState.readingFiles = false;
    if (teamState.browser !== view && teamState.browser?.request && teamConnected()) {
      requestTeamFiles(teamState.browser);
      return;
    }
    teamIndicators(); if (teamVisible()) renderTeam();
  }
}

function renderTeamFiles(view) {
  const {revision,title,note,branch,directory,query,page} = view;
  const parts = directory ? directory.split('/') : [], online = teamConnected();
  const activeQuery = document.activeElement?.id === 'teamFileQuery';
  const pageBody = !online ? '<p class="notice error" role="alert">连接已断开，请返回团队库重新连接。</p>'
    : view.error ? `<div role="alert" class="notice error">${esc(view.error)} <button class="btn" id="teamFileRetry">重试</button></div>`
    : !page ? '<p role="status">正在读取文件目录…</p>'
    : !page.files.length ? `<p role="status">${query ? '没有匹配的文件。' : '这个目录没有文件。'}</p>`
    : `<table class="team-file-list"><thead><tr><th scope="col">${query?'文件路径':'名称'}</th><th scope="col">大小</th></tr></thead><tbody>${page.files.map((entry,i) => {
      const dir = entry.kind === 'dir', name = query ? entry.path : entry.path.split('/').pop();
      return `<tr><td>${dir ? `<button class="team-path-button" data-team-folder="${i}">${icon('folder')}${esc(name)}</button>` : `<span class="team-path-label">${icon('file')}<code>${esc(name)}</code></span>`}</td><td>${dir?'—':esc(fmt(entry.bytes))+' B'}</td></tr>`;
    }).join('')}</tbody></table>`;
  $('#content').innerHTML = `<section class="team-library team-files" aria-label="项目版本文件"><div class="team-header"><div><button class="btn" id="teamFileBack">${icon('arrow-left')}返回团队库</button><h2>${esc(title)}</h2><p>${esc(branch)} · ${esc(note)}</p><code>${esc(revision)}</code></div></div>
    <p class="subtle">这里只显示文件目录和大小。要阅读对话正文，请返回团队库并导入整个项目。</p>
    <form class="team-file-search"><label for="teamFileQuery">搜索整个版本</label><input type="search" id="teamFileQuery" value="${esc(view.draft)}" placeholder="输入文件名或路径" maxlength="256" ${!online?'disabled':''}/><button class="btn" ${!online?'disabled':''}>搜索</button></form>
    <nav aria-label="文件目录" class="team-file-crumbs">${['根目录', ...parts].map((part,i)=>`<button class="team-path-button" data-team-crumb="${i}" ${!online?'disabled':''}>${esc(part)}</button>`).join('<span aria-hidden="true">/</span>')}${query?`<span> / 搜索：${esc(query)}</span>`:''}</nav>
    <div class="team-file-body" aria-busy="${online && !view.error && !page}">${pageBody}</div>
    ${online && page?.total ? `<div class="team-file-pages"><span role="status">${fmt(page.offset+1)}–${fmt(page.offset+page.files.length)} / ${fmt(page.total)} 项</span><button class="btn" id="teamFilePrev" ${page.offset===0?'disabled':''}>上一页</button><button class="btn" id="teamFileNext" ${page.offset+TEAM_FILE_PAGE>=page.total?'disabled':''}>下一页</button></div>`:''}</section>`;
  $('#teamFileBack').onclick = () => { teamState.browser=null; renderTeam(); };
  const input = $('#teamFileQuery'); input.oninput=()=>{ view.draft=input.value; };
  if (activeQuery && online) input.focus({preventScroll:true});
  input.form.onsubmit = e => { e.preventDefault(); requestTeamFiles(view,{query:input.value.trim(),offset:0}); };
  const navigate = path => requestTeamFiles(view,{directory:path,query:'',draft:'',offset:0});
  document.querySelectorAll('[data-team-folder]').forEach(b=>b.onclick=()=>navigate(page.files[Number(b.dataset.teamFolder)].path));
  document.querySelectorAll('[data-team-crumb]').forEach(b=>b.onclick=()=>navigate(parts.slice(0,Number(b.dataset.teamCrumb)).join('/')));
  if ($('#teamFileRetry')) $('#teamFileRetry').onclick=()=>requestTeamFiles(view);
  if ($('#teamFilePrev')) $('#teamFilePrev').onclick=()=>requestTeamFiles(view,{offset:Math.max(0,page.offset-TEAM_FILE_PAGE)});
  if ($('#teamFileNext')) $('#teamFileNext').onclick=()=>requestTeamFiles(view,{offset:page.offset+TEAM_FILE_PAGE});
  updateTeamProgress(); icons();
}

function openTeamProjectAction(operation, item) {
  const dialog = $('#workspaceDialog');
  const pruning = operation === 'cache_prune', restoring = operation === 'project_restore';
  if (teamWorking() || (pruning ? !teamState.connection?.configured : !teamConnected() || teamState.error)) return;
  const project = item.id || item.project, title = item.title || project, action = teamOperationNames[operation];
  const description = pruning
    ? '仅删除当前连接配置在本机的此项目下载缓存。不会删除服务器项目、导入到 Science 的项目或恢复备份；需要时可重新下载。'
    : restoring
      ? '恢复后，项目及其所有版本将重新出现在团队会话库。不会覆盖同名标识的现有项目。'
      : '项目的所有分支和版本将从团队会话库移出，所有成员都将受到影响。可在“已移出项目”中恢复；不会删除本机下载或已导入到 Science 的项目。';
  dialog.oncancel = null;
  dialog.innerHTML = `<form><div class="dialog-heading"><h2 id="workspaceTitle">${action}</h2></div>
    <div class="reader-body team-project-confirm"><strong>${esc(title)}</strong><p>${description}</p>
    ${teamProgressPanel('teamProjectActionProgress')}<p class="err" id="teamProjectActionError" role="alert" hidden></p></div>
    <div class="dialog-actions"><button type="button" class="btn" id="teamProjectActionCancel" autofocus>取消</button><button class="btn ${restoring?'primary':'danger'}" id="teamProjectActionSubmit">${action}</button></div></form>`;
  const form = dialog.querySelector('form');
  $('#teamProjectActionCancel').onclick = () => dialog.close();
  form.onsubmit = async event => {
    event.preventDefault();
    teamFormBusy(form, true);
    const params = pruning ? {project} : restoring ? {trash_id:item.trash_id} : {project,expected_heads:[...item.heads]};
    try {
      const result = await teamOperation(operation, params);
      closeTeamForm(form);
      if (pruning) {
        notice(result.removed ? `${title}：已清理本机下载${result.bytes > 0 ? ' · '+teamBytes(result.bytes) : ''}` : `${title}：没有可清理的本机下载`);
      } else {
        if (teamState.data) {
          if (restoring) teamState.data.trashed = (teamState.data.trashed || []).filter(p => p.trash_id !== item.trash_id);
          else {
            teamState.data.projects = teamState.data.projects.filter(p => p.id !== project);
            teamState.data.trashed = [...(teamState.data.trashed || []), {project, title, trash_id:result.trash_id}];
            delete teamState.branchViews[project];
          }
        }
        teamState.trashOpen = true;
        notice(`${title}：${restoring?'已恢复到团队库':'已移出团队库，可在已移出项目中恢复'}`);
        await loadTeam(true);
      }
    } catch (error) {
      teamFormError(form, '#teamProjectActionError', error);
    } finally {
      teamFormBusy(form, false);
      teamIndicators();
      if (teamVisible()) renderTeam();
    }
  };
  bindTeamDialog(dialog); dialog.showModal(); updateTeamProgress(); icons();
}

function teamTrashPanel(trashed, remoteDisabled, localDisabled) {
  if (!trashed.length) return '';
  return `<details class="team-trash" id="teamTrash" ${teamState.trashOpen?'open':''}>
    <summary><strong>已移出项目</strong><span class="badge">${fmt(trashed.length)}</span></summary>
    <p class="subtle">恢复后，团队成员可再次访问该项目和所有版本。</p>
    ${trashed.map((p, i) => `<div class="team-trash-row"><div><strong>${esc(p.title || p.project)}</strong><code>${esc(p.project)}</code></div><div class="actions"><button class="btn quiet" data-team-prune-trashed="${i}" ${localDisabled}>清理本机下载</button><button class="btn" data-team-restore="${i}" ${remoteDisabled}>恢复共享项目</button></div></div>`).join('')}
    </details>`;
}

function renderTeam() {
  document.body.classList.remove('session-detail');
  if (teamState.browser) { renderTeamFiles(teamState.browser); return; }
  const data = teamState.data, projects = data?.projects || [], trashed = data?.trashed || [];
  const checking = teamState.task?.operation === 'check' && teamState.task.status === 'running';
  const remoteDisabled = teamWorking() || !teamConnected() || !data || teamState.error ? 'disabled' : '';
  const localDisabled = teamWorking() || !teamState.connection?.configured ? 'disabled' : '';
  $('#content').innerHTML = `<section class="team-library">${teamState.task ? teamProgressPanel("teamProgress") : ""}${teamServerPanel()}
    <div class="team-header"><div><h2>共享研究版本</h2></div><div class="actions"><button class="btn" id="teamExport" ${teamWorking()?'disabled':''}>导出完整项目</button><button class="btn" id="teamImport" ${teamWorking()?'disabled':''}>导入本地包</button><button class="btn" id="teamCheck" ${teamWorking()||!teamConnected()?'disabled':''}>${icon('refresh-cw')}检查更新</button><button class="btn primary" id="teamPublish" ${remoteDisabled}>${icon('upload')}发布会话包</button></div></div>
    <p class="subtle">${checking ? '正在读取团队版本…' : data ? '上次检查：' + esc(teamDate(data.checked_at)) : teamConnected() ? '点击“检查更新”读取团队版本' : '尚未连接'}</p>
    ${teamState.error?`<div class="notice error" role="alert">${esc(teamState.error)}${data?'；下方为上次缓存，当前远端状态未知。':''}</div>`:''}
    ${teamState.result?`<div class="team-result" role="status">${esc(teamState.result)}</div>`:''}
    <div class="team-projects">${projects.map((p, pi) => `<article class="team-project"><div class="team-project-heading"><div><h3>${esc(p.title)}</h3><code>${esc(p.id)}</code></div><div class="actions team-project-actions"><span class="badge ${p.has_update?'active':''}">${!teamConnected()||teamState.error?'缓存版本':p.diverged?'有并行分支':p.has_update?'有新版本':'本机已获取 / 已发布'}</span><button class="btn" data-team-project-import="${pi}" ${remoteDisabled}>导入整个项目</button><details class="team-project-menu"><summary class="btn quiet">更多操作 ${icon('chevron-down')}</summary><div class="team-project-menu-list"><button class="btn quiet" data-team-prune="${pi}" ${localDisabled}>清理本机下载</button><button class="btn quiet danger" data-team-trash="${pi}" ${remoteDisabled}>移出团队库</button></div></details></div></div>
      <div class="team-branch-filter"><label for="teamBranchFilter${pi}">分支</label><select id="teamBranchFilter${pi}" data-team-branch="${pi}"><option value="">全部分支</option>${teamBranches(p).map(b=>`<option value="${esc(b.name)}" ${teamState.branchViews[p.id]===b.name?'selected':''}>${esc(b.name)}${b.has_update?' · 有新版本':''}${b.heads.length>1?' · 并行更新':''}</option>`).join('')}</select></div>
      ${p.diverged?'<p class="team-warning">同一分支有并行更新，双方版本均已保留。请分别下载比较，再决定如何整合。</p>':''}
      <div class="team-revisions">${p.revisions.map((r, ri) => `<div class="team-revision" ${teamState.branchViews[p.id] && teamState.branchViews[p.id] !== (r.branch || 'main') ? 'hidden' : ''}><div><strong>${esc(r.note)}</strong><p>${esc(r.branch || 'main')} · ${esc(r.author)} · ${esc(teamDate(r.created_at))} · ${teamBytes(r.package.bytes)} · ${fmt(r.file_count)} 个文件</p><code title="${esc(r.git_commit)}">Git ${esc(r.git_commit.slice(0,10))}</code>${p.heads.includes(r.revision)?'<span class="badge">分支最新版本</span>':''}</div><div class="actions"><button class="btn" data-team-files="${pi}:${ri}" ${remoteDisabled}>浏览文件</button><button class="btn" data-team-diff="${pi}:${ri}" ${remoteDisabled}>查看变化</button><button class="btn" data-team-download="${pi}:${ri}" ${remoteDisabled}>${icon('download')}下载</button></div></div>`).join('')}</div></article>`).join('') || (!data||checking||!teamConnected()||teamState.error?'':`<div class="empty">${icon('cloud-upload')}<strong>还没有共享会话</strong><span>发布一个已导出的 ZIP 包，其他成员即可获取。</span></div>`)}</div>
    ${teamTrashPanel(trashed, remoteDisabled, localDisabled)}
  </section>`;
  const trash = $('#teamTrash');
  if (trash) trash.ontoggle = () => { if (trash.isConnected) teamState.trashOpen = trash.open; };
  const library = $('#content .team-library');
  library.addEventListener('pointerdown', event => {
    for (const menu of library.querySelectorAll('.team-project-menu[open]')) {
      if (!menu.contains(event.target)) menu.open = false;
    }
  });
  for (const menu of library.querySelectorAll('.team-project-menu')) {
    menu.addEventListener('focusout', event => {
      // A null target can mean a pointer press on a non-focusing WebKit button.
      // Do not remove the hit target before its click event is dispatched.
      if (event.relatedTarget && !$('#workspaceDialog').open && !menu.contains(event.relatedTarget)) menu.open = false;
    });
    menu.addEventListener('keydown', event => {
      if (event.key === 'Escape' && menu.open) {
        event.stopPropagation(); menu.open = false; menu.querySelector('summary').focus();
      }
    });
  }
  for (const [selector, operation, items] of [['data-team-trash','project_trash',projects], ['data-team-prune','cache_prune',projects],
    ['data-team-restore','project_restore',trashed], ['data-team-prune-trashed','cache_prune',trashed]]) {
    document.querySelectorAll(`[${selector}]`).forEach(button => {
      button.onclick = () => openTeamProjectAction(operation, items[Number(button.getAttribute(selector))]);
    });
  }
  $('#teamCheck').onclick = () => loadTeam(true);
  $('#teamPublish').onclick = openTeamPublish;
  document.querySelectorAll('[data-team-branch]').forEach(select => {
    select.onchange=()=>{teamState.branchViews[projects[Number(select.dataset.teamBranch)].id]=select.value;renderTeam();};
  });
  $('#teamExport').onclick = openTeamExport;
  $('#teamImport').onclick = () => openTeamImport();
  const selected = key => { const [pi, ri] = key.split(':').map(Number); return [projects[pi], projects[pi].revisions[ri]]; };
  document.querySelectorAll('[data-team-files]').forEach(button => button.onclick = () => {
    const [p,r] = selected(button.dataset.teamFiles);
    teamState.browser = {project:p.id, title:p.title, revision:r.revision, branch:r.branch || 'main', note:r.note,
      directory:'', query:'', draft:'', offset:0};
    requestTeamFiles(teamState.browser);
  });
  document.querySelectorAll('[data-team-project-import]').forEach(button => button.onclick = () => {
    openTeamImport(projects[Number(button.dataset.teamProjectImport)]);
  });
  document.querySelectorAll('[data-team-download]').forEach(button => button.onclick = async () => {
    const [p, r] = selected(button.dataset.teamDownload);
    try {
      const result = await teamOperation('download', {project:p.id, revision:r.revision});
      teamState.result = '';
      notice(`${p.title}：已下载并校验`);
      acknowledgeTeamDownload(p.id, r.revision);
    } catch (e) { notice(String(e.message || e), true); }
    finally { if (teamVisible()) renderTeam(); }
  });
  document.querySelectorAll('[data-team-diff]').forEach(button => button.onclick = async () => {
    const [p, r] = selected(button.dataset.teamDiff);
    try {
      const result = await teamOperation('compare', {project:p.id, before:r.parents[0]||null, after:r.revision});
      if (!teamVisible()) return;
      const dialog = $('#workspaceDialog');
      dialog.innerHTML = `<div class="dialog-heading"><h2 id="workspaceTitle">版本变化</h2><button class="icon-btn" id="closeTeamDiff" aria-label="关闭版本变化">${icon('x')}</button></div><div class="reader-body"><p>${esc(r.note)} · ${esc(r.author)}</p><p class="subtle">${r.parents.length?'与首个父版本比较':'初次发布'} · ${result.total} 个文件变化${result.truncated?'（显示前 2000 项）':''}</p><div class="team-diff">${result.changes.map(c=>`<div><span class="badge">${{added:'新增',removed:'删除',modified:'修改'}[c.change]||'变化'}</span><code>${esc(c.path)}</code></div>`).join('')||'<p>包内文件内容没有变化。</p>'}</div><p class="subtle">这里比较包内文件的内容校验和；完整项目包可通过“导入 Science”恢复，普通 Markdown ZIP 只支持下载。</p></div>`;
      $('#closeTeamDiff').onclick = () => dialog.close(); bindTeamDialog(dialog); dialog.showModal(); updateTeamProgress(); icons();
    } catch (e) { notice(String(e.message || e), true); }
    finally { if (teamVisible()) renderTeam(); }
  });
  bindTeamServer(); teamIndicators(); updateTeamProgress(); icons();
}

function openTeamPublish() {
  const projects = teamState.data?.projects || [], dialog = $('#workspaceDialog');
  const archive = teamState.lastArchive;
  dialog.innerHTML = `<form id="teamPublishForm"><header class="dialog-heading"><div><h2 id="workspaceTitle">发布会话包</h2><p class="subtle" title="${esc(teamState.connection?.config?.remote_root || '')}">团队会话库 · ${esc(teamTarget())}</p></div></header>
    <div class="reader-body team-publish-body">
      <section class="team-publish-section" aria-labelledby="teamPublishTarget"><h3 id="teamPublishTarget">发布目标</h3>
        <div class="team-publish-grid">
          <div class="field"><label for="teamProject">共享项目</label><select id="teamProject" autofocus><option value="">新建共享项目</option>${projects.map(p=>`<option value="${esc(p.id)}">${esc(p.title)}</option>`).join('')}</select></div>
          <div class="field"><label for="teamBranch">分支</label><select id="teamBranch"><option value="main">main</option></select></div>
          <div class="field" id="teamNewBranchField" hidden><label for="teamNewBranch">新分支名称</label><input id="teamNewBranch" maxlength="80" placeholder="例如：member/analysis" /></div>
          <div class="field" id="teamBaseField" hidden><label for="teamBase">起始版本</label><select id="teamBase"></select></div>
          <div class="field team-publish-wide"><label for="teamTitle">项目名称</label><input id="teamTitle" required maxlength="200" value="${esc(teamState.lastTitle)}" /></div>
        </div>
        <label class="team-publish-check" id="teamMergeLabel" hidden><input type="checkbox" id="teamMerge" /><span>我已比较并整合所有并行版本，将此包作为合并版本发布。</span></label>
      </section>
      <section class="team-publish-section" aria-labelledby="teamPublishFile"><h3 id="teamPublishFile">会话包</h3>
        ${archive ? `<div class="team-publish-archive" id="teamArchiveSummary" title="${esc(archive)}">${icon('file-archive')}<div><strong>本次导出的 ZIP</strong><small>${esc(archive.split(/[\\/]/).pop())}</small></div><button type="button" class="btn" id="teamChangeArchive" aria-controls="teamPathField" aria-expanded="false">更换</button></div>` : ''}
        <div class="field" id="teamPathField" ${archive?'hidden':''}><label for="teamPath">本机 ZIP 路径</label><input id="teamPath" required value="${esc(archive)}" placeholder="粘贴 ZIP 的绝对路径" /></div>
        ${teamState.lastArchiveSha ? '<label class="team-publish-check" id="teamCleanupLabel"><input type="checkbox" id="teamCleanup" /><span>发布成功后删除本次导出的本机 ZIP</span></label>' : ''}
      </section>
      <section class="team-publish-section" aria-labelledby="teamPublishDetails"><h3 id="teamPublishDetails">版本说明</h3>
        <div class="team-publish-grid">
          <div class="field"><label for="teamAuthor">发布人</label><input id="teamAuthor" required maxlength="100" value="${esc(teamState.data?.author||'')}" /></div>
          <div class="field"><label for="teamNote">本次修改</label><textarea id="teamNote" required maxlength="2000" rows="2" placeholder="例如：补充图表和分析结果"></textarea></div>
        </div>
      </section>
      ${teamProgressPanel("teamArchiveProgress")}<p class="err" id="teamPublishError" role="alert" hidden></p>
    </div><div class="dialog-actions"><button type="button" class="btn" id="teamPublishCancel">取消</button><button class="btn primary" id="teamPublishSubmit">发布版本</button></div></form>`;
  const selectedProject=()=>projects.find(p=>p.id===$('#teamProject').value);
  const updateBranchFields=()=>{
    const project=selectedProject(), creating=$('#teamBranch').value==='__new__';
    $('#teamNewBranchField').hidden=!creating; $('#teamNewBranch').required=creating;
    $('#teamBaseField').hidden=!creating; $('#teamBase').required=creating;
    const branch=teamBranches(project).find(b=>b.name===$('#teamBranch').value);
    const diverged=!creating && (branch?.heads.length || 0)>1;
    $('#teamMergeLabel').hidden=!diverged;
    $('#teamMerge').required=diverged; $('#teamMerge').checked=false;
  };
  $('#teamProject').onchange = () => {
    const project=selectedProject();
    $('#teamTitle').value=project?.title || teamState.lastTitle;
    $('#teamBranch').innerHTML=teamBranches(project).map(b=>`<option value="${esc(b.name)}">${esc(b.name)}</option>`).join('')+(project?'<option value="__new__">新建分支…</option>':'');
    if (project && teamState.branchViews[project.id]) $('#teamBranch').value=teamState.branchViews[project.id];
    $('#teamBase').innerHTML='<option value="">选择起始版本</option>'+(project?.revisions || []).map(r=>`<option value="${esc(r.revision)}">${esc(r.branch || 'main')} · ${esc(r.author)} · ${esc(r.note)} · ${esc(r.revision.slice(0,10))}</option>`).join('');
    updateBranchFields();
  };
  $('#teamBranch').onchange=updateBranchFields;
  const archivePath = $('#teamPath'), cleanup = $('#teamCleanup');
  const changeArchive = $('#teamChangeArchive'), pathField = $('#teamPathField'), summary = $('#teamArchiveSummary');
  const showPath = open => {
    pathField.hidden = !open;
    if (changeArchive) {
      changeArchive.setAttribute('aria-expanded', String(open));
      changeArchive.textContent = open ? '收起' : '更换';
    }
  };
  if (changeArchive) changeArchive.onclick = () => {
    const open = pathField.hidden || !archivePath.value.trim();
    showPath(open);
    if (open) archivePath.focus();
  };
  archivePath.oninput = () => {
    const path = archivePath.value.trim(), changed = path !== archive;
    if (summary) {
      summary.title = path;
      summary.querySelector('strong').textContent = changed ? '本机 ZIP' : '本次导出的 ZIP';
      summary.querySelector('small').textContent = path.split(/[\\/]/).pop() || '尚未填写路径';
    }
    if (cleanup) {
      cleanup.disabled = changed;
      if (changed) cleanup.checked = false;
    }
  };
  archivePath.oninvalid = () => showPath(true);
  $('#teamPublishCancel').onclick = () => dialog.close();
  $('#teamPublishForm').onsubmit = async event => {
    event.preventDefault();
    const project = projects.find(p=>p.id===$('#teamProject').value);
    const params = {project:project?.id || 'p-'+crypto.randomUUID().replaceAll('-',''), title:$('#teamTitle').value.trim(),
      path:$('#teamPath').value.trim(), author:$('#teamAuthor').value.trim(), note:$('#teamNote').value.trim(),
      branch:$('#teamBranch').value==='__new__'?$('#teamNewBranch').value.trim():$('#teamBranch').value,
      expected_heads:teamBranches(project).find(b=>b.name===$('#teamBranch').value)?.heads || [],
      base_revision:$('#teamBranch').value==='__new__'?$('#teamBase').value:null};
    if (cleanup?.checked && params.path === teamState.lastArchive) params.cleanup_sha256 = teamState.lastArchiveSha;
    const form = event.target; teamFormBusy(form, true);
    try {
      const result = await teamOperation('publish', params);
      closeTeamForm(form); teamState.result = '';
      if (result.local_archive_removed) { teamState.lastArchive = ''; teamState.lastArchiveSha = ''; }
      notice(`${params.title}：已发布${result.local_archive_removed ? '，已删除本次导出的 ZIP' : params.cleanup_sha256 ? '，本机 ZIP 未删除' : ''}`);
      rememberTeamPublication(result.manifest, params);
    } catch(e) {
      teamFormError(form, '#teamPublishError', e);
      // Require a refresh/reopen after a remote conflict; keep the selected ZIP intact.
    } finally { teamFormBusy(form, false); if(teamVisible())renderTeam(); }
  };
  bindTeamDialog(dialog); dialog.showModal(); updateTeamProgress(); icons();
}

function archiveSummary(result) {
  const c = result.counts || {};
  return `${fmt(c.frames || 0)} 个会话节点 · ${fmt(result.messages ?? c.frame_messages ?? 0)} 条消息 · ${fmt(c.frame_branch_archives || 0)} 个历史分支 · ${fmt(c.artifact_versions || 0)} 个附件版本 · ${fmt(result.files || 0)} 个文件`;
}

async function openTeamExport() {
  const dialog = $('#workspaceDialog');
  try {
    const result = await teamOperation('archive_projects', {});
    if (!teamVisible()) return;
    dialog.innerHTML = `<form id="teamExportForm"><div class="dialog-heading"><h2 id="workspaceTitle">导出完整项目</h2></div><div class="reader-body">
      <p>选择项目后，将全部主会话、子会话、完整消息、分支和托管附件打包。导出只保存在本机；发布版本时才通过 SFTP 上传。</p>
      <div class="field"><label for="archiveProject">本机 Science 项目</label><select id="archiveProject" required>${result.projects.map(p=>`<option value="${esc(p.key)}">${esc(p.title)}（${p.sessions} 个主会话）</option>`).join('')}</select></div>
      ${result.warnings?.length?`<p class="subtle">${esc(result.warnings.join('；'))}</p>`:''}
      <p class="subtle">包不包含账号凭据、计算环境和任意外部目录；缺失的必需附件会阻止导出。</p>
      ${teamProgressPanel("teamArchiveProgress")}<p class="err" id="teamArchiveError" role="alert" hidden></p></div>
      <div class="dialog-actions"><button class="btn" type="button" id="teamArchiveCancel">取消</button><button class="btn primary" id="teamArchiveSubmit" ${result.projects.length?'':'disabled'}>导出 ZIP</button></div></form>`;
    $('#teamArchiveCancel').onclick = () => dialog.close();
    dialog.oncancel = null;
    $('#teamExportForm').onsubmit = async event => {
      event.preventDefault(); const form = event.target, key = $('#archiveProject').value; teamFormBusy(form, true);
      try {
        const exported = await teamOperation('archive_export', {key});
        teamState.lastArchive = exported.path; teamState.lastArchiveSha = exported.sha256; teamState.lastTitle = exported.title;
        teamState.result = `已导出“${exported.title}” · ${archiveSummary(exported)}。可点击“发布会话包”上传。`;
        closeTeamForm(form);
      } catch(e) { teamFormError(form, '#teamArchiveError', e); }
      finally { teamFormBusy(form, false); if(teamVisible())renderTeam(); }
    };
    bindTeamDialog(dialog); dialog.showModal(); updateTeamProgress(); icons();
  } catch(e) { notice(String(e.message||e),true); }
  finally { if(teamVisible())renderTeam(); }
}

function defaultTeamImportRevision(project) {
  const branches = teamBranches(project);
  const selectedBranch = teamState.branchViews[project.id];
  const branch = selectedBranch ? branches.find(b => b.name === selectedBranch)
    : branches.find(b => b.name === 'main') || (branches.length === 1 ? branches[0] : null);
  const head = branch?.heads.length === 1 ? branch.heads[0] : null;
  return project.revisions.some(r => r.revision === head) ? head : '';
}

function openTeamImport(remote = null) {
  const dialog = $('#workspaceDialog');
  const initialRevision = remote ? defaultTeamImportRevision(remote) : '';
  dialog.innerHTML = `<form id="teamImportForm"><div class="dialog-heading"><h2 id="workspaceTitle">${remote?'导入整个项目':'导入 Science'}</h2></div><div class="reader-body">
    ${remote?`<p><strong>${esc(remote.title)}</strong></p><div class="field"><label for="teamImportRevision">项目版本</label><select id="teamImportRevision" required>
      <option value="" disabled ${initialRevision?'':'selected'}>请选择要导入的确切版本</option>
      ${remote.revisions.map(r => `<option value="${esc(r.revision)}" ${r.revision===initialRevision?'selected':''}>${esc(r.branch||'main')} · ${remote.heads.includes(r.revision)?'分支最新':'历史版本'} · ${esc(teamDate(r.created_at))} · ${esc(r.author)} · ${esc(r.note.slice(0,70))} · ${esc(r.revision.slice(0,10))}</option>`).join('')}
    </select></div><p>将下载并校验所选版本的整项目包，包含该版本中的全部对话和归档清单内的文件，再导入本机 Claude Science。</p>`:`<div class="field"><label for="archivePath">完整项目 ZIP 绝对路径</label><input id="archivePath" required value="${esc(teamState.lastArchive)}" placeholder="/Users/你的名字/Downloads/project.zip" /></div>`}
    <p>导入会创建带“共享”标记的独立项目副本，并保留原数据库恢复点。已有对话不会被覆盖；同一个包不会重复导入。</p>
    <p class="subtle">导入时会暂时关闭空闲 Science，验证后重新打开。有任务运行时会拒绝导入。账号凭据、执行权限和计算环境需在本机配置。</p>
    <p class="subtle">“仅验证”会在隔离目录运行 Science 原生导入器，不更改本机历史。普通 Markdown / 旧阅读包需重新导出为完整项目包。</p>
    ${teamProgressPanel("teamArchiveProgress")}<p class="team-result" id="teamArchiveVerification" hidden></p><p class="err" id="teamArchiveError" role="alert" hidden></p></div>
    <div class="dialog-actions"><button class="btn" type="button" id="teamArchiveCancel">取消</button><button class="btn" type="submit" value="trial" id="teamArchiveTrial">仅验证</button><button class="btn primary" type="submit" value="import" id="teamArchiveSubmit">导入 Science</button></div></form>`;
  $('#teamArchiveCancel').onclick = () => dialog.close();
  dialog.oncancel = null;
  const revisionSelect = $('#teamImportRevision'), downloadedPaths = new Map();
  if (revisionSelect) {
    const update = () => {
      $('#teamArchiveTrial').disabled = $('#teamArchiveSubmit').disabled = !revisionSelect.value;
      $('#teamArchiveError').hidden = $('#teamArchiveVerification').hidden = true;
    };
    revisionSelect.onchange = update;
    update();
  }
  $('#teamImportForm').onsubmit = async event => {
    event.preventDefault(); const form = event.target, apply = event.submitter?.value === 'import';
    const revision = revisionSelect?.value;
    if (remote && !remote.revisions.some(r => r.revision === revision)) return;
    let path = remote ? downloadedPaths.get(revision) : $('#archivePath').value.trim();
    teamFormBusy(form, true); $('#teamArchiveError').hidden=true;
    try {
      if (remote && !path) {
        const downloaded = await teamOperation('download', {project:remote.id, revision});
        path = downloaded.path;
        downloadedPaths.set(revision, path);
        acknowledgeTeamDownload(remote.id, revision);
      }
      const result = await teamOperation(apply?'archive_import':'archive_trial', {path});
      const summary = `${result.message}\n${archiveSummary(result)}`;
      if (apply) { teamState.result = summary; closeTeamForm(form); }
      else { const node = form.querySelector('#teamArchiveVerification'); node.hidden=false; node.textContent=summary; if (!dialog.open || !dialog.contains(form)) teamState.result=summary; }

    } catch(e) { teamFormError(form, '#teamArchiveError', e); }
    finally { teamFormBusy(form, false); if(teamVisible())renderTeam(); }
  };
  bindTeamDialog(dialog); dialog.showModal(); updateTeamProgress(); icons();
}
