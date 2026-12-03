function sshApprovalsSection() {
  const mode = state.config.mode === 'official' ? '官方账号' : '第三方 API';
  return `<section class="preference-group" aria-labelledby="sshApprovalHeading">
    <h2 id="sshApprovalHeading">SSH 批量审批</h2>
    <div class="preference-panel">
      <div class="preference-row"><div class="preference-label">远程命令自动审批<span>管理当前${mode}模式下 Science 的主机授权</span></div>
      <button type="button" class="btn" id="loadSshApprovals">查看主机</button></div>
      <div class="ssh-approvals" id="sshApprovalHosts" hidden></div>
    </div></section>`;
}

function bindSshApprovals() {
  const load = $('#loadSshApprovals'), list = $('#sshApprovalHosts');
  load.onclick = () => action(async () => {
    list.hidden = false;
    list.textContent = '正在读取 SSH 主机…';
    try {
      const result = await call('science_ssh_approvals');
      if (list.isConnected) renderSshApprovals(list, result);
    } catch (error) {
      list.textContent = '暂时无法读取主机，请启动当前模式的 Science 后刷新。';
      throw error;
    } finally {
      load.textContent = '刷新主机';
    }
  });
}

function renderSshApprovals(list, result, selected = new Set()) {
  const hosts = result.hosts;
  const failures = result.failures || [];
  const canSelect = host => !host.restricted && (host.automatic || (result.allowed && host.active));
  const checkable = hosts.filter(canSelect);
  const messages = [];
  if (!result.allowed) messages.push('组织策略当前禁止开启 SSH 自动审批。');
  if (!hosts.length) messages.push('暂无 SSH 主机。可在 Science 的「设置 → 计算资源」添加。');
  list.innerHTML = messages.map(text => `<p class="subtle">${text}</p>`).join('') + (hosts.length ? `
    <div class="ssh-batch-toolbar">
      <label class="ssh-select"><input type="checkbox" id="sshSelectAll" aria-label="全选可管理主机">全选</label>
      <span class="subtle" id="sshSelection" role="status"></span>
      <div class="actions"><button type="button" class="btn" id="sshRevoke">撤销允许</button>
      <button type="button" class="btn primary" id="sshEnable">自动允许</button></div>
    </div>
    <div class="ssh-host-list">${hosts.map(host => {
      const name = esc(host.key.slice(4));
      const status = host.restricted ? '已有其他全局规则' : host.automatic ? '已全局允许' : '逐次审批';
      return `<label class="ssh-host"><input type="checkbox" value="${esc(host.key)}" aria-label="选择 ${name}" ${canSelect(host) ? '' : 'disabled'}>
        <span>${name}</span><small class="${host.automatic ? 'ssh-allowed' : ''}">${host.active ? '' : '已停用 · '}${status}</small></label>`;
    }).join('')}</div>` : '') + (failures.length ? `
      <ul class="ssh-failures" aria-label="未完成的主机">${failures.map(failure =>
        `<li>${esc(failure.key.slice(4))} · ${esc(failure.message)}</li>`).join('')}</ul>` : '');
  if (!hosts.length) return;

  const all = list.querySelector('#sshSelectAll');
  const enable = list.querySelector('#sshEnable'), revoke = list.querySelector('#sshRevoke');
  const boxes = [...list.querySelectorAll('.ssh-host input')];
  function chosen(enabled) {
    return checkable.filter(host => selected.has(host.key) && Boolean(host.automatic) !== enabled);
  }
  function update() {
    const count = checkable.filter(host => selected.has(host.key)).length;
    list.querySelector('#sshSelection').textContent = `已选 ${count} / ${hosts.length} 台`;
    all.disabled = !checkable.length;
    all.checked = count > 0 && count === checkable.length;
    all.indeterminate = count > 0 && count < checkable.length;
    enable.disabled = !chosen(true).length;
    revoke.disabled = !chosen(false).length;
    boxes.forEach(box => { box.checked = !box.disabled && selected.has(box.value); });
  }
  all.onchange = () => {
    selected.clear();
    if (all.checked) checkable.forEach(host => selected.add(host.key));
    update();
  };
  boxes.forEach(box => {
    box.onchange = () => {
      if (box.checked) selected.add(box.value);
      else selected.delete(box.value);
      update();
    };
  });
  function submit(enabled) {
    return action(async () => {
      const keys = chosen(enabled).map(host => host.key);
      if (!keys.length) return;
      const names = keys.slice(0, 6).map(key => key.slice(4)).join('、') + (keys.length > 6 ? ' 等' : '');
      const question = enabled ? `允许 ${keys.length} 台主机自动执行远程命令？` : `撤销 ${keys.length} 台主机的全局允许？`;
      const detail = enabled ? '后续命令将以你的 SSH 用户身份执行，Science 会省略命令预览。' : 'Science 将按其余适用规则审批后续命令。';
      if (!await confirmAction(question, `${names}。${detail}`) || !list.isConnected) return;
      try {
        const updated = await call('science_ssh_approvals', { change: { hosts: keys, enabled, instance: result.instance } });
        if (!list.isConnected) return;
        const failed = new Set((updated.failures || []).map(failure => failure.key));
        keys.forEach(key => { if (!failed.has(key)) selected.delete(key); });
        renderSshApprovals(list, updated, selected);
        const summary = `已${enabled ? '允许' : '撤销'} ${keys.length - failed.size} 台主机`;
        notice(failed.size ? `${summary}，${failed.size} 台未完成。请查看列表。` : `${summary}。`, Boolean(failed.size));
      } catch (error) {
        list.textContent = '请刷新主机，核对当前授权状态后再操作。';
        throw error;
      }
    });
  }
  enable.onclick = () => submit(true);
  revoke.onclick = () => submit(false);
  update();
}
