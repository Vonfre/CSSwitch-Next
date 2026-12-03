import { test, expect } from '@playwright/test';

async function fillServer(page) {
  await page.locator('#teamHostname').fill('team.example.invalid');
  await page.locator('#teamRemoteRoot').fill('/srv/team-library');
}

async function setup(page, {connect = true} = {}) {
  await page.addInitScript(() => {
    const revision = 'r-' + 'a'.repeat(32);
    window.teamFixture = {host:'team.example.invalid',root:'/srv/team-library',namespace:'csswitch-v1',checked_at:Date.now(),author:'Alice',trashed:[],projects:[{
      id:'bamboo',title:'毛竹基因组分析',heads:[revision],has_update:true,diverged:false,revisions:[{
        revision,parents:[],title:'毛竹基因组分析',author:'Bob',note:'新增表达量分析与结果表',created_at:Date.now(),package:{bytes:3400000},file_count:23,git_commit:'f'.repeat(40)
      }]
    }]};
    window.connection = {configured:false,connected:false,status:'disconnected',config:{hostname:'',username:'',port:'',identity_file:'',remote_root:''},last_connected_at:null,error:''};
    const saved = localStorage.getItem('test-server-config');
    if (saved) {window.connection.config = JSON.parse(saved);window.connection.configured = true;window.connection.status='unverified';window.connection.last_connected_at=Date.now()-60000;}
    window.teamCalls=[];window.teamListeners={};
    window.__TAURI__={event:{listen:async(name,handler)=>{window.teamListeners[name]=handler;return()=>{};}},core:{invoke:async(cmd,args={})=>{
      window.teamCalls.push({cmd,args});
      if(cmd==='get_config')return {mode:'official',provider:'',connections:[],proxy_port:18992,sandbox_port:8991};
      if(cmd==='app_version')return '0.9.1';
      if(cmd==='status')return {proxy:'amber',sandbox:'amber'};
      if(cmd==='environment_manage')return {enabled:false,checks:[],observations:{},history:[]};
      if(cmd==='check_update')return {available:false};
      if(cmd==='subscription_manage')return {accounts:[],ready_accounts:0,native:{},science:{}};
      if(cmd==='workspace_manage')return {sessions:[]};
      if(cmd==='read_logs')return {team:'[1795500000000] [download] SFTP 已启动\n',proxy:'',sandbox:''};
      if(cmd!=='team_manage')return {};
      const {operation,params}=args;
      if(operation==='connection_status')return structuredClone(window.connection);
      if(operation==='connection_save'||operation==='connection_connect') {
        window.connection.config=params.config;window.connection.configured=true;window.connection.connected=false;window.connection.status='disconnected';window.connection.error='';
        localStorage.setItem('test-server-config',JSON.stringify(params.config));
        if(operation==='connection_connect') {
          if(window.teamHoldConnect)await new Promise(resolve=>{window.teamReleaseConnect=resolve;});
          if(window.teamLoginFail) {window.connection.error='Permission denied';window.connection.status='error';throw new Error('Permission denied');}
          window.connection.connected=true;window.connection.status='connected';window.connection.last_connected_at=Date.now();
        }
        return structuredClone(window.connection);
      }
      if(operation==='connection_disconnect') {window.connection.connected=false;window.connection.status='disconnected';return structuredClone(window.connection);}
      if(operation==='check') {
        if(window.teamHoldCheck)await new Promise(resolve=>{window.teamReleaseCheck=resolve;});
        if(window.teamOffline) {window.connection.connected=false;window.connection.status='error';window.connection.error='team.example.invalid 连接失败';throw new Error('team.example.invalid 连接失败');}
        return structuredClone(window.teamFixture);
      }
      if(operation==='project_trash') {
        if(window.teamTrashConflict)throw new Error('团队项目版本已更新，请刷新后重试');
        const index=window.teamFixture.projects.findIndex(p=>p.id===params.project);
        window.trashedFixture=window.teamFixture.projects.splice(index,1)[0];
        const result={project:params.project,trash_id:'trash-bamboo-1',title:window.trashedFixture.title};
        window.teamFixture.trashed.push(result);
        return result;
      }
      if(operation==='project_restore') {
        const record=window.teamFixture.trashed.find(p=>p.trash_id===params.trash_id);
        window.teamFixture.trashed=window.teamFixture.trashed.filter(p=>p!==record);
        window.teamFixture.projects.push(window.trashedFixture);
        return {project:record.project};
      }
      if(operation==='cache_prune')return {removed:1,bytes:4194304};
      if(operation==='publish') {
        if(window.teamHoldPublish) {
          window.teamListeners['team-transfer']?.({payload:{operation:'publish',message:'SFTP 上传：package.zip',percent:28,total:1000000,phase:'upload'}});
          await new Promise(resolve=>{window.teamReleasePublish=resolve;});
        }
        if(window.teamPublishFail)throw new Error('团队版本已更新，请刷新后比较');
        window.teamFixture.projects[0].has_update=false;
        return {remote_path:'/srv/team-library/csswitch-v1/projects/bamboo/r-new'};
      }
      if(operation==='download') {
        window.teamListeners['team-transfer']?.({payload:{message:'正在校验下载…'}});
        if(window.teamHoldDownload)await new Promise(resolve=>{window.teamReleaseDownload=resolve;});
        window.teamFixture.projects[0].has_update=false;
        return {path:'/Users/test/team-library/package.zip',git_bundle:'/Users/test/team-library/history.bundle'};
      }
      if(operation==='files') {
        if(window.filesHold) await new Promise(resolve=>{window.filesRelease=resolve;});
        if(window.filesOffline) {window.connection.connected=false;window.connection.status='error';throw new Error('SFTP 已断开');}
        if(window.filesFail) throw new Error('文件清单不可读');
        const folder='records', paths=[{path:'README.md',kind:'file',bytes:45},
          ...Array.from({length:105},(_,i)=>({path:`records/item-${String(i).padStart(3,'0')}.csv`,kind:'file',bytes:i})),
          {path:'records/<img onerror=window.xss=true>.csv',kind:'file',bytes:1024}];
        const entries=params.query ? paths.filter(f=>f.path.includes(params.query)) : params.directory===folder ? paths.slice(1) : [{path:folder,kind:'dir',bytes:0},paths[0]];
        return {files:entries.slice(params.offset,params.offset+100),total:entries.length,offset:params.offset};
      }
      if(operation==='compare')return {total:2,truncated:false,changes:[{path:'records/messages.jsonl',change:'modified'},{path:'files/<img src=x onerror=window.xss=true>.csv',change:'added'}]};
      throw new Error(operation);
    }}};
  });
  await page.goto('/');
  await page.locator('.nav-item[data-view="team"]').click();
  if(connect) {
    await fillServer(page);
    await page.locator('#teamConnect').click();
    await expect(page.locator('.team-project')).toBeVisible();
  }
}

test('project removal needs confirmation, keeps versions in recycle list, and supports restore',async({page})=>{
  await setup(page);
  const modal=page.locator('#workspaceDialog');
  const menu=page.locator('.team-project-menu');
  await expect(menu.getByRole('button',{name:'移出团队库',includeHidden:true})).toBeHidden();
  await menu.locator('summary').focus();
  await page.keyboard.press('Enter');
  await expect(menu.getByRole('button',{name:'移出团队库'})).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(menu.getByRole('button',{name:'移出团队库',includeHidden:true})).toBeHidden();
  await menu.locator('summary').click();
  await page.getByRole('button',{name:'移出团队库'}).click();
  await expect(modal).toContainText('所有成员都将受到影响');
  await expect(modal).toContainText('毛竹基因组分析');
  await expect(modal.getByRole('button',{name:'取消'})).toBeFocused();
  await modal.getByRole('button',{name:'取消'}).click();
  expect(await page.evaluate(()=>window.teamCalls.some(c=>c.args.operation==='project_trash'))).toBe(false);
  await page.getByRole('button',{name:'移出团队库'}).click();
  await modal.getByRole('button',{name:'移出团队库'}).click();
  await expect(page.locator('.team-project')).toHaveCount(0);
  await expect(page.locator('#teamTrash')).toContainText('毛竹基因组分析');
  const restore=page.getByRole('button',{name:'恢复共享项目'});
  await restore.click();
  await modal.getByRole('button',{name:'恢复共享项目'}).click();
  await expect(page.locator('.team-project')).toBeVisible();
  await expect(page.locator('#teamTrash')).toHaveCount(0);
  const requests=await page.evaluate(()=>window.teamCalls.filter(c=>['project_trash','project_restore','cache_prune','check'].includes(c.args.operation)).map(c=>c.args));
  expect(requests.map(c=>c.operation)).toEqual(['check','project_trash','check','project_restore','check']);
  expect(requests[1].params).toEqual({project:'bamboo',expected_heads:['r-'+'a'.repeat(32)]});
  expect(requests[3].params).toEqual({trash_id:'trash-bamboo-1'});
});

test('both project menu actions survive pointer focus loss before click',async({page})=>{
  await setup(page);
  const menu=page.locator('.team-project-menu'), summary=menu.locator('summary');
  for(const name of ['清理本机下载','移出团队库']) {
    if (!(await menu.evaluate(el=>el.open))) await summary.click();
    // WebKit may blur the summary without moving focus to a clicked button.
    await summary.focus();
    const button=menu.getByRole('button',{name});
    await button.evaluate(el=>el.addEventListener('mousedown',ev=>{ev.preventDefault();document.activeElement.blur();},{once:true}));
    await button.click();
    await expect(page.locator('#workspaceDialog')).toBeVisible();
    await expect(page.locator('#workspaceTitle')).toHaveText(name);
    await page.locator('#teamProjectActionCancel').click();
  }
  expect(await page.evaluate(()=>window.teamCalls.some(c=>['project_trash','cache_prune'].includes(c.args.operation)))).toBe(false);
});

test('stale project removal keeps the shared project and shows conflict',async({page})=>{
  await setup(page);
  await page.evaluate(()=>{window.teamTrashConflict=true;});
  await page.locator('.team-project-menu summary').click();
  await page.getByRole('button',{name:'移出团队库'}).click();
  await page.locator('#workspaceDialog').getByRole('button',{name:'移出团队库'}).click();
  await expect(page.locator('#teamProjectActionError')).toContainText('团队项目版本已更新');
  await expect(page.locator('.team-project')).toBeVisible();
  await expect(page.locator('#teamTrash')).toHaveCount(0);
});

test('configured offline session may clean only local downloads',async({page})=>{
  await setup(page);
  await page.evaluate(()=>{window.teamOffline=true;});
  await page.locator('#teamCheck').click();
  await expect(page.locator('.team-library .notice')).toContainText('当前远端状态未知');
  await page.locator('.team-project-menu summary').click();
  await expect(page.getByRole('button',{name:'移出团队库'})).toBeDisabled();
  await page.getByRole('button',{name:'清理本机下载'}).click();
  const modal=page.locator('#workspaceDialog');
  await expect(modal).toContainText('不会删除服务器项目、导入到 Science 的项目或恢复备份');
  await modal.getByRole('button',{name:'清理本机下载'}).click();
  await expect(modal).not.toBeVisible();
  await expect(page.locator('.team-project')).toBeVisible();
  const requests=await page.evaluate(()=>window.teamCalls.filter(c=>['project_trash','project_restore','cache_prune','check'].includes(c.args.operation)).map(c=>c.args));
  expect(requests.map(c=>c.operation)).toEqual(['check','check','cache_prune']);
  expect(requests[2].params).toEqual({project:'bamboo'});
});

test('version browser navigates directories and breadcrumbs, paginates, searches complete revision, and returns',async({page})=>{
  await setup(page);
  await page.getByRole('button',{name:'浏览文件'}).click();
  const browser=page.getByRole('region',{name:'项目版本文件'}), table=browser.getByRole('table');
  await expect(browser).toContainText('main · 新增表达量分析与结果表');
  await expect(table.getByRole('row')).toHaveCount(3);
  await expect(table).toContainText('45 B');
  await expect(browser.getByRole('button',{name:/导入/})).toHaveCount(0);
  await page.screenshot({path:test.info().outputPath('browser-preview.png')});
  await browser.getByRole('button',{name:'records',exact:true}).click();
  await expect(table.getByRole('row')).toHaveCount(101);
  await expect(browser.getByRole('button',{name:'上一页'})).toBeDisabled();
  await browser.getByRole('button',{name:'下一页'}).click();
  await expect(table.getByRole('row')).toHaveCount(7);
  await expect(table).toContainText('<img onerror=window.xss=true>.csv');
  await expect(table.locator('img')).toHaveCount(0);
  await expect(browser.getByRole('button',{name:'下一页'})).toBeDisabled();
  await browser.getByRole('button',{name:'上一页'}).click();
  await expect(table.getByRole('row')).toHaveCount(101);
  const query=browser.getByLabel('搜索整个版本');await query.fill('README'); await query.press('Enter');
  await expect(table.getByRole('row')).toHaveCount(2);await expect(table).toContainText('README.md');
  const params=await page.evaluate(()=>window.teamCalls.filter(c=>c.args.operation==='files').map(c=>c.args.params));
  const ids={project:'bamboo',revision:'r-'+'a'.repeat(32)};
  expect(params).toEqual([{...ids,query:'',directory:'',offset:0},{...ids,query:'',directory:'records',offset:0},
    {...ids,query:'',directory:'records',offset:100},{...ids,query:'',directory:'records',offset:0},{...ids,query:'README',offset:0}]);
  await query.fill('不存在');await query.press('Enter');await expect(browser).toContainText('没有匹配的文件');
  await browser.getByRole('button',{name:'根目录'}).click();await expect(table).toContainText('records');
  await browser.getByRole('button',{name:'返回团队库'}).click();await expect(page.locator('.team-project')).toBeVisible();
  expect(await page.evaluate(()=>window.teamCalls.some(c=>['download','archive_import'].includes(c.args.operation)))).toBe(false);
});

test('version browser serializes requests and never restores an abandoned result',async({page})=>{
  await setup(page);await page.evaluate(()=>{window.filesHold=true;});
  await page.getByRole('button',{name:'浏览文件'}).click();
  await expect(page.getByRole('status').filter({hasText:'正在读取文件目录'})).toBeVisible();
  const query=page.getByLabel('搜索整个版本');
  await query.fill('item-001');await query.press('Enter');await query.fill('item-104');await query.press('Enter');
  await page.evaluate(()=>{window.filesHold=false;window.filesRelease();});
  await expect(page.getByRole('table')).toContainText('records/item-104.csv');await expect(page.getByRole('table')).not.toContainText('README');
  expect(await page.evaluate(()=>window.teamCalls.filter(c=>c.args.operation==='files').map(c=>c.args.params.query))).toEqual(['','item-104']);
  await page.evaluate(()=>{window.filesHold=true;});await query.fill('');await query.press('Enter');
  await page.getByRole('button',{name:'返回团队库'}).click();await expect(page.locator('.team-project')).toBeVisible();
  await page.evaluate(()=>{window.filesHold=false;window.filesRelease();});
  await expect(page.getByRole('button',{name:'浏览文件'})).toBeEnabled();await expect(page.locator('.team-files')).toHaveCount(0);
});

test('version browser retries a read error, blocks reads after disconnect and returns to cached library',async({page})=>{
  await setup(page);await page.evaluate(()=>{window.filesFail=true;});await page.getByRole('button',{name:'浏览文件'}).click();
  await expect(page.getByRole('alert')).toContainText('文件清单不可读');
  await page.evaluate(()=>{window.filesFail=false;});await page.getByRole('button',{name:'重试'}).click();
  await expect(page.getByRole('table')).toContainText('README.md');
  await page.evaluate(()=>{window.filesOffline=true;});await page.getByRole('button',{name:'records',exact:true}).click();
  await expect(page.getByRole('alert')).toContainText('连接已断开');await expect(page.getByLabel('搜索整个版本')).toBeDisabled();
  await expect(page.locator('#teamFileImport')).toHaveCount(0);
  await page.getByRole('button',{name:'返回团队库'}).click();await expect(page.getByRole('button',{name:'浏览文件'})).toBeDisabled();
  await expect(page.getByRole('button',{name:'导入整个项目'})).toBeDisabled();
  await expect(page.locator('.team-project')).toContainText('缓存版本');
});

test('independent session pages and no remote read before login',async({page})=>{
  await setup(page,{connect:false});
  await expect(page.locator('.nav-item[data-view="sessions"]')).toBeVisible();
  await expect(page.locator('.nav-item[data-view="team"]')).toHaveAttribute('aria-current','page');
  await expect(page.locator('#teamConnectionStatus')).toHaveText('尚未配置服务器');
  await expect(page.locator('#teamCheck')).toBeDisabled();
  await expect(page.locator('#teamPublish')).toBeDisabled();
  expect(await page.evaluate(()=>window.teamCalls.some(c=>c.args.operation==='check'))).toBe(false);
  await fillServer(page);
  await page.locator('#teamUsername').fill('alice');
  await page.locator('#teamPort').fill('2222');
  await page.locator('#teamSaveConnection').click();
  await expect(page.locator('#teamConnectionStatus')).toContainText('配置已保存');
  expect(await page.evaluate(()=>window.teamCalls.some(c=>c.args.operation==='check'))).toBe(false);
  await page.locator('.nav-item[data-view="sessions"]').click();
  await expect(page.locator('.session-browser')).toBeVisible();
  await page.locator('.nav-item[data-view="team"]').click();
  await expect(page.locator('#teamUsername')).toHaveValue('alice');
  await page.locator('#teamConnect').click();
  await expect(page.locator('#teamConnectionStatus')).toHaveText('已连接');
  const login=await page.evaluate(()=>window.teamCalls.find(c=>c.args.operation==='connection_connect'));
  expect(login.args.params.config).toMatchObject({username:'alice',port:'2222'});
});

test('custom SSH connection is saved offline and uses the selected directory',async({page})=>{
  await setup(page,{connect:false});
  await fillServer(page);
  await page.locator('#teamPort').fill('2222');
  await page.locator('#teamUsername').fill('test-member');
  await page.locator('#teamIdentity').fill('/synthetic/key-path');
  const calls=()=>page.evaluate(()=>window.teamCalls.filter(c=>c.cmd==='team_manage' && c.args.operation!=='connection_status').map(c=>c.args));
  expect(await calls()).toEqual([]);
  await page.locator('#teamSaveConnection').click();
  await expect(page.locator('#teamConnectionStatus')).toContainText('配置已保存');
  const config={hostname:'team.example.invalid',remote_root:'/srv/team-library',port:'2222',username:'test-member',identity_file:'/synthetic/key-path'};
  expect(await calls()).toEqual([{operation:'connection_save',params:{config}}]);
  await page.reload(); await page.locator('.nav-item[data-view="team"]').click();
  await expect(page.locator('#teamRemoteRoot')).toHaveValue('/srv/team-library'); expect(await calls()).toEqual([]);
  await page.locator('#teamConnect').click(); await expect(page.locator('.team-project')).toBeVisible();
  expect(await calls()).toEqual([{operation:'connection_connect',params:{config}},{operation:'check',params:{}}]);
  const details=page.locator('#teamServerSettings'), summary=details.locator('summary');
  await expect(summary).toContainText('test-member@team.example.invalid:2222');
  await expect(details).not.toHaveAttribute('open','');
  await expect(page.locator('#teamHostname')).toBeHidden();
  await expect(summary).toBeVisible();
  expect((await summary.boundingBox()).height).toBeLessThanOrEqual(44);
  await summary.focus(); await page.keyboard.press('Enter');
  await expect(details.locator('.team-server-info')).toContainText('上次登录验证成功');
  await expect(page.locator('#teamHostname')).toHaveValue('team.example.invalid');
  await summary.click(); await page.setViewportSize({width:360,height:720});
  await expect(summary).toContainText('已连接');
  expect(await summary.evaluate(el=>el.scrollWidth<=el.clientWidth+1)).toBe(true);
  expect(await calls()).toHaveLength(2);
});

test('failed and pending login cannot read remote data; retry succeeds',async({page})=>{
  await setup(page,{connect:false});
  await fillServer(page);
  await page.evaluate(()=>{window.teamHoldConnect=true;window.teamLoginFail=true;});
  await page.locator('#teamConnect').click();
  await expect(page.locator('#teamConnect')).toBeDisabled();
  expect(await page.evaluate(()=>window.teamCalls.some(c=>c.args.operation==='check'))).toBe(false);
  await page.evaluate(()=>window.teamReleaseConnect());
  await expect(page.locator('.team-library [role="alert"]')).toContainText('Permission denied');
  await expect(page.locator('#teamPublish')).toBeDisabled();
  await page.evaluate(()=>{window.teamHoldConnect=false;window.teamLoginFail=false;});
  await page.locator('#teamConnect').click();
  await expect(page.locator('.team-project')).toBeVisible();
});

test('successful login is visible while version listing is still pending',async({page})=>{
  await setup(page,{connect:false});
  await fillServer(page);
  await page.evaluate(()=>{window.teamHoldCheck=true;});
  await page.locator('#teamConnect').click();
  await expect(page.locator('#teamConnectionStatus')).toHaveText('已连接');
  await expect(page.locator('#teamCheck')).toBeDisabled();
  await expect(page.locator('#teamDisconnect')).toBeDisabled();
  await expect(page.locator('.team-library')).toContainText('正在读取团队版本');
  await expect(page.getByText('还没有共享会话')).toHaveCount(0);
  await page.evaluate(()=>window.teamReleaseCheck());
  await expect(page.locator('#teamCheck')).toBeEnabled();
  await expect(page.locator('.team-project')).toBeVisible();
});

test('page refresh checks once and does not block switching to local sessions',async({page})=>{
  await setup(page);
  await page.evaluate(()=>{window.teamHoldCheck=true;window.teamFixture.projects=[];});
  await page.locator('#refreshBtn').click();
  await expect(page.locator('.team-library')).toContainText('正在读取团队版本');
  await page.locator('.nav-item[data-view="sessions"]').click();
  await expect(page.locator('.session-browser')).toBeVisible();
  await expect(page.locator('#teamTransferBanner')).toBeHidden();
  await page.evaluate(()=>window.teamListeners['team-transfer']({payload:{operation:'check',message:'正在读取分支列表',percent:38}}));
  await expect(page.locator('#teamTransferBanner')).toBeHidden();
  await page.locator('.nav-item[data-view="team"]').click();
  await expect(page.locator('#teamCheck')).toBeDisabled();
  await expect(page.locator('.team-library [data-team-message]')).toHaveText('正在读取分支列表');
  await expect(page.locator('.team-library')).toContainText('正在读取团队版本');
  await page.locator('.nav-item[data-view="sessions"]').click();
  await page.evaluate(()=>window.teamReleaseCheck());
  await expect(page.locator('#teamTransferBanner')).not.toBeVisible();
  await expect(page.locator('.session-browser')).toBeVisible();
  await page.locator('.nav-item[data-view="team"]').click();
  await expect(page.getByText('还没有共享会话')).toBeVisible();
  expect(await page.evaluate(()=>window.teamCalls.filter(c=>c.args.operation==='check').length)).toBe(2);
});

for (const failed of [false, true]) {
  test(`late version check ${failed ? 'failure' : 'updates'} stays in the team library`, async ({page}) => {
    await setup(page);
    await page.evaluate(failed => {
      window.teamHoldCheck = true; window.teamOffline = failed;
      const copy = structuredClone(window.teamFixture.projects[0]);
      copy.id = 'second-project'; copy.heads = ['r-' + 'b'.repeat(32)];
      window.teamFixture.projects.push(copy);
    }, failed);
    await page.locator('#teamCheck').click();
    await expect(page.locator('.team-library [data-team-task]')).toHaveText('检查团队版本');
    await page.locator(`.nav-item[data-view="${failed ? 'environment' : 'logs'}"]`).click();
    await expect(page.locator('#teamTransferBanner')).toBeHidden();
    await page.evaluate(()=>window.teamReleaseCheck());
    await expect(page.locator('#teamBadge')).toHaveText(failed ? '团队连接失败' : '团队更新 · 2');
    await expect(page.locator('#teamTransferBanner')).toBeHidden();
    await expect(page.locator('#notice')).toBeHidden();
    await expect(page.locator('#pageTitle')).toHaveText(failed ? '环境检测' : '运行日志');
    await page.locator('#teamBadge').click();
    if (failed) await expect(page.locator('.team-library [role="alert"]')).toContainText('连接失败');
    else await expect(page.locator('.team-project')).toHaveCount(2);
  });
}

test('team badge opens its own page and the version detail returns to the team list',async({page})=>{
  await setup(page);
  const team = page.locator('.nav-item[data-view="team"]');
  const local = page.locator('.nav-item[data-view="sessions"]');
  await local.click();
  await expect(local).toHaveAttribute('aria-current','page');
  await expect(page.locator('#pageTitle')).toHaveText('本机会话');
  await page.locator('#teamBadge').click();
  await expect(team).toHaveAttribute('aria-current','page');
  await expect(page.locator('#pageTitle')).toHaveText('团队会话库');
  await page.getByRole('button',{name:'浏览文件'}).click();
  await expect(page.locator('.team-files')).toBeVisible();
  await local.click();
  await expect(page.locator('.session-browser')).toBeVisible();
  await team.click();
  await page.getByRole('button',{name:'浏览文件'}).click();
  await page.getByRole('button',{name:'返回团队库'}).click();
  await expect(team).toHaveAttribute('aria-current','page');
  await expect(page.locator('.team-project')).toBeVisible();
});

test('disconnect clears remote results and saved settings require new verification after restart',async({page})=>{
  await setup(page);
  await page.locator('#teamServerSettings summary').click();
  await page.locator('#teamDisconnect').click();
  await expect(page.locator('#teamConnectionForm')).toBeVisible();
  await expect(page.locator('.team-project')).toHaveCount(0);
  await expect(page.locator('#teamPublish')).toBeDisabled();
  await expect(page.locator('#teamBadge')).not.toBeVisible();
  await page.reload();
  await page.locator('.nav-item[data-view="team"]').click();
  await expect(page.locator('#teamConnectionStatus')).toHaveText('待重新验证');
  expect(await page.evaluate(()=>window.teamCalls.some(c=>c.args.operation==='check'))).toBe(false);
  await page.locator('#teamConnect').click();
  await expect(page.locator('.team-project')).toBeVisible();
});

test('local archive export and import remain available without server login',async({page})=>{
  await setup(page,{connect:false});await archiveMocks(page);
  await page.locator('#teamExport').click();
  await page.locator('#teamArchiveSubmit').click();
  await expect(page.locator('.team-result')).toContainText('21,245');
  await page.locator('#teamImport').click();
  await page.locator('#teamArchiveTrial').click();
  await expect(page.locator('#teamArchiveVerification')).toContainText('本机历史未修改');
  expect(await page.evaluate(()=>window.teamCalls.some(c=>c.args.operation==='check'))).toBe(false);
});

test('shows SFTP target, authors, revision and safe file comparison',async({page})=>{
  await setup(page);
  await expect(page.locator('#teamServerSettings summary')).toContainText('team.example.invalid');
  await expect(page.getByText('共享目录：SFTP · /srv/team-library')).toBeHidden();
  await expect(page.locator('.team-project')).toContainText('Bob');
  await expect(page.locator('#teamBadge')).toHaveText('团队更新 · 1');
  await page.getByRole('button',{name:'查看变化',exact:true}).click();
  await expect(page.locator('#workspaceDialog')).toContainText('records/messages.jsonl');
  await expect(page.locator('#workspaceDialog img')).toHaveCount(0);
  await expect(page.locator('#workspaceDialog')).toContainText('<img src=x');
  expect(await page.evaluate(()=>window.xss)).toBeUndefined();
  await page.locator('#closeTeamDiff').click();
  await page.screenshot({path:test.info().outputPath('team-library.png'),fullPage:true});
});

test('publishes existing project with checked parent revision',async({page})=>{
  await setup(page);
  await page.locator('#teamPublish').click();
  await page.locator('#teamProject').selectOption('bamboo');
  await page.locator('#teamPath').fill('/Users/test/Downloads/science-export.zip');
  await page.locator('#teamNote').fill('补充验证结果');
  await page.locator('#teamPublishSubmit').click();
  await expect(page.locator('#workspaceDialog')).not.toBeVisible();
  await expect(page.locator('.team-library .team-result')).toHaveCount(0);
  await expect(page.locator('.team-project')).toContainText('本机已获取 / 已发布');
  const pub=await page.evaluate(()=>window.teamCalls.find(c=>c.args.operation==='publish'));
  expect(pub.args.params).toMatchObject({project:'bamboo',author:'Alice',note:'补充验证结果',expected_heads:['r-'+'a'.repeat(32)]});
});

test('failed refresh marks cached results unknown and blocks publication',async({page})=>{
  await setup(page);
  await page.evaluate(()=>{window.teamOffline=true;});
  await page.locator('#teamCheck').click();
  await expect(page.locator('.team-library [role="alert"]')).toContainText('当前远端状态未知');
  await expect(page.locator('#teamPublish')).toBeDisabled();
  await expect(page.locator('#teamBadge')).toHaveText('团队连接失败');
  await expect(page.locator('.team-project')).toContainText('缓存版本');
});

test('download finishes without persistent progress or path clutter',async({page})=>{
  await setup(page);
  await page.evaluate(()=>{window.teamHoldDownload=true;});
  await page.getByRole('button',{name:'下载',exact:true}).click();
  await expect(page.locator('#teamProgress')).toHaveText('正在校验下载…');
  await expect(page.locator('#teamPublish')).toBeDisabled();
  await page.evaluate(()=>window.teamReleaseDownload());
  await expect(page.locator('.team-library .team-result')).toHaveCount(0);
  await expect(page.locator('.team-library [data-team-progress]')).not.toBeVisible();
  await expect(page.locator('#teamBadge')).not.toBeVisible();
});

test('manual checks only: idle time, tab switches and downloads never refresh the server',async({page})=>{
  await setup(page);
  await page.clock.install();
  const checks=()=>page.evaluate(()=>window.teamCalls.filter(c=>c.args.operation==='check').length);
  expect(await checks()).toBe(1);
  await page.clock.fastForward(125000);
  expect(await checks()).toBe(1);
  await page.locator('[data-view="logs"]').click();
  await page.locator('.nav-item[data-view="team"]').click();
  expect(await checks()).toBe(1);
  await page.getByRole('button',{name:'下载',exact:true}).click();
  await expect(page.locator('.team-project')).toContainText('本机已获取 / 已发布');
  await expect(page.locator('.team-result')).toHaveCount(0);
  expect(await checks()).toBe(1);
  await page.locator('#teamCheck').click();
  await expect.poll(checks).toBe(2);
});

test('live progress survives navigation and SFTP lines render safely in logs',async({page})=>{
  await setup(page);
  await page.evaluate(()=>{window.teamHoldDownload=true;});
  await page.getByRole('button',{name:'下载',exact:true}).click();
  await page.evaluate(()=>window.teamListeners['team-transfer']({payload:{operation:'download',message:'SFTP 下载：package.zip',phase:'download',percent:42,total:1000000}}));
  await expect(page.locator('.team-library progress')).toHaveAttribute('value','42');
  expect((await page.locator('.team-library [data-team-progress]').boundingBox()).height).toBeLessThan(90);
  await page.locator('[data-view="logs"]').click();
  await page.locator('[data-log="team"]').click();
  await expect(page.locator('#teamTransferBanner')).toBeVisible();
  await expect(page.locator('#teamTransferBanner progress')).toHaveAttribute('value','42');
  await page.evaluate(()=>window.teamListeners['team-log']({payload:{line:'[1795500001000] [download] <img src=x onerror=alert(1)> 42%\n'}}));
  await expect(page.locator('#logText')).toContainText('<img src=x');
  await expect(page.locator('#logText img')).toHaveCount(0);
  await page.evaluate(()=>window.teamListeners['team-transfer']({payload:{operation:'download',message:'校验 SHA-256',phase:'verify',completed:500,total:1000,percent:50}}));
  await expect(page.locator('#teamTransferBanner progress')).toHaveAttribute('value','50');
  await page.evaluate(()=>window.teamReleaseDownload());
  await expect(page.locator('#pageTitle')).toHaveText('运行日志');
  await expect(page.locator('#teamTransferBanner')).not.toBeVisible();
  await page.locator('.nav-item[data-view="team"]').click();
  await expect(page.locator('.team-library [data-team-progress]')).not.toBeVisible();
  await expect(page.locator('.team-project')).toContainText('本机已获取 / 已发布');
  await expect(page.locator('.team-result')).toHaveCount(0);
});

test('upload dialog can continue in background without blocking navigation',async({page})=>{
  await setup(page);
  await page.evaluate(()=>{window.teamHoldPublish=true;});
  await page.locator('#teamPublish').click();
  await page.locator('#teamProject').selectOption('bamboo');
  await page.locator('#teamPath').fill('/Users/test/package.zip');
  await page.locator('#teamNote').fill('后台上传测试');
  await page.locator('#teamPublishSubmit').click();
  await expect(page.locator('#workspaceDialog progress')).toHaveAttribute('value','28');
  await expect(page.locator('#teamPublishSubmit')).toBeDisabled();
  await page.locator('[data-team-background]').click();
  await page.locator('[data-view="logs"]').click();
  await expect(page.locator('#pageTitle')).toHaveText('运行日志');
  await expect(page.locator('#teamTransferBanner')).toContainText('上传会话包');
  await page.evaluate(()=>window.teamReleasePublish());
  await expect(page.locator('#teamTransferBanner')).not.toBeVisible();
  await page.locator('.nav-item[data-view="team"]').click();
  await expect(page.locator('.team-result')).toHaveCount(0);
  await expect(page.locator('.team-project')).toContainText('本机已获取 / 已发布');
});

test('verification exposes measured progress and failure never looks completed',async({page})=>{
  await setup(page);await archiveMocks(page);
  await page.evaluate(()=>{
    const original=window.__TAURI__.core.invoke;
    window.__TAURI__.core.invoke=async(cmd,args={})=>{
      if(args.operation==='archive_trial') {
        window.teamListeners['team-transfer']({payload:{operation:'archive_trial',message:'解包并校验完整项目',phase:'verify',percent:37.5,completed:300,total:800}});
        await new Promise(resolve=>{window.releaseVerify=resolve;});
        throw new Error('会话包校验失败');
      }
      return original(cmd,args);
    };
  });
  await page.locator('#teamImport').click();
  await page.locator('#archivePath').fill('/Users/test/package.zip');
  await page.locator('#teamArchiveTrial').click();
  await expect(page.locator('#workspaceDialog progress')).toHaveAttribute('value','37.5');
  await page.locator('#workspaceDialog [data-team-logs]').click();
  await expect(page.locator('#pageTitle')).toHaveText('运行日志');
  await page.evaluate(()=>window.releaseVerify());
  await expect(page.locator('#teamTransferBanner')).toContainText('会话包校验失败');
  await expect(page.locator('#teamTransferBanner progress')).not.toBeVisible();
});

test('publication conflict keeps the local package path and shows the reason',async({page})=>{
  await setup(page);
  await page.evaluate(()=>{window.teamPublishFail=true;});
  await page.locator('#teamPublish').click();
  await page.locator('#teamProject').selectOption('bamboo');
  await page.locator('#teamPath').fill('/Users/test/package.zip');
  await page.locator('#teamNote').fill('研究更新');
  await page.locator('#teamPublishSubmit').click();
  await expect(page.locator('#teamPublishError')).toContainText('团队版本已更新');
  await expect(page.locator('#teamPath')).toHaveValue('/Users/test/package.zip');
  await expect(page.locator('#teamPublishSubmit')).toBeEnabled();
});

test('parallel branches need explicit merge acknowledgement',async({page})=>{
  await setup(page);
  await page.evaluate(()=>{window.teamFixture.projects[0].diverged=true;window.teamFixture.projects[0].heads.push('r-'+'b'.repeat(32));});
  await page.locator('#teamCheck').click();
  await expect(page.locator('.team-warning')).toBeVisible();
  await page.locator('#teamPublish').click();
  await page.locator('#teamProject').selectOption('bamboo');
  await expect(page.locator('#teamMerge')).toHaveAttribute('required','');
  await page.locator('#teamPath').fill('/Users/test/merged.zip');
  await page.locator('#teamNote').fill('整合两个分支');
  await page.locator('#teamPublishSubmit').click();
  expect(await page.evaluate(()=>window.teamCalls.filter(c=>c.args.operation==='publish').length)).toBe(0);
  await page.locator('#teamMerge').check();
  await page.locator('#teamPublishSubmit').click();
  await expect(page.locator('#workspaceDialog')).not.toBeVisible();
  const parents=await page.evaluate(()=>window.teamCalls.find(c=>c.args.operation==='publish').args.params.expected_heads);
  expect(parents).toHaveLength(2);
});

test('narrow layout keeps actions within the viewport',async({page})=>{
  await page.setViewportSize({width:390,height:844});
  await setup(page);
  const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth);
  expect(overflow).toBe(false);
  await expect(page.locator('#teamPublish')).toBeInViewport();
});

async function archiveMocks(page) {
  await page.evaluate(() => {
    const original = window.__TAURI__.core.invoke;
    window.__TAURI__.core.invoke = async (cmd,args={}) => {
      if(cmd!=='team_manage' || !args.operation.startsWith('archive_'))return original(cmd,args);
      window.teamCalls.push({cmd,args});
      if(args.operation==='archive_projects')return {projects:[{key:'org:proj_1',title:'毛竹完整历史',sessions:12}],warnings:[]};
      if(args.operation==='archive_export')return {path:'/Users/test/full.zip',sha256:'a'.repeat(64),title:'毛竹完整历史',counts:{frames:245,frame_messages:21245,frame_branch_archives:2,artifact_versions:1350},files:2111};
      if(window.archiveFail)throw new Error('Science 仍有任务运行，请任务结束后再导入');
      return {message:args.operation==='archive_trial'?'Science 原生导入验证通过；本机历史未修改。':'已导入独立项目副本：毛竹 [共享 12345678]',counts:{frames:245,frame_messages:21245},files:2111,report:'/Users/test/verification.json',backup:args.operation==='archive_import'?'/Users/test/before.db':undefined};
    };
  });
}

test('exports full project and reuses archive path in publication',async({page})=>{
  await setup(page);await archiveMocks(page);
  await page.locator('#teamExport').click();
  await expect(page.locator('#workspaceDialog')).toContainText('完整消息');
  await page.locator('#teamArchiveSubmit').click();
  await expect(page.locator('.team-library .team-result')).toContainText('21,245');
  await expect(page.locator('.team-library .team-result')).not.toContainText('/Users/test/');
  await page.locator('#teamPublish').click();
  await expect(page.locator('#teamProject')).toBeFocused();
  await expect(page.locator('#teamPath')).toHaveValue('/Users/test/full.zip');
  await expect(page.locator('#teamPath')).toBeHidden();
  await expect(page.locator('#teamArchiveSummary')).toContainText('full.zip');
  await expect(page.locator('#teamArchiveSummary')).not.toContainText('/Users/test/');
  const cleanup = page.locator('#teamCleanup');
  await expect(cleanup).not.toBeChecked();
  expect((await cleanup.boundingBox()).width).toBeLessThan(22);
  if (process.env.CSSWITCH_PUBLISH_SCREENSHOT) {
    await page.locator('#workspaceDialog').screenshot({path:process.env.CSSWITCH_PUBLISH_SCREENSHOT});
  }
  await page.setViewportSize({width:390,height:550});
  await expect(page.locator('#teamPublishSubmit')).toBeInViewport();
  expect(await page.locator('#workspaceDialog').evaluate(el=>el.scrollWidth <= el.clientWidth)).toBe(true);
  await cleanup.check();
  await page.locator('#teamChangeArchive').click();
  await expect(page.locator('#teamPath')).toBeFocused();
  await page.locator('#teamPath').fill('/Users/test/replacement.zip');
  await expect(cleanup).not.toBeChecked();
  await expect(cleanup).toBeDisabled();
  await expect(page.locator('#teamArchiveSummary')).toContainText('replacement.zip');
  await page.locator('#teamChangeArchive').click();
  await expect(page.locator('#teamPath')).toBeHidden();
  await expect(page.locator('#teamPublishSubmit')).toBeInViewport();
  expect(await page.evaluate(()=>window.teamCalls.find(c=>c.args.operation==='archive_export').args.params.key)).toBe('org:proj_1');
});

test('local validation and import are distinct explicit actions',async({page})=>{
  await setup(page);await archiveMocks(page);
  await page.locator('#teamImport').click();
  await page.locator('#archivePath').fill('/Users/test/full.zip');
  await page.locator('#teamArchiveTrial').click();
  await expect(page.locator('#teamArchiveVerification')).toContainText('本机历史未修改');
  expect(await page.evaluate(()=>window.teamCalls.filter(c=>c.args.operation==='archive_import').length)).toBe(0);
  await page.locator('#teamArchiveSubmit').click();
  await expect(page.locator('#workspaceDialog')).not.toBeVisible();
  await expect(page.locator('.team-library .team-result')).toContainText('独立项目副本');
  await expect(page.locator('.team-library .team-result')).not.toContainText('before.db');
});

test('project import downloads the selected revision first and preserves errors for retry',async({page})=>{
  await setup(page);await archiveMocks(page);
  await page.getByRole('button',{name:'导入整个项目'}).click();
  await expect(page.locator('#teamImportRevision')).toHaveValue('r-'+'a'.repeat(32));
  await expect(page.locator('#workspaceDialog')).toContainText('全部对话');
  await page.evaluate(()=>{window.archiveFail=true;});
  await page.locator('#teamArchiveSubmit').click();
  await expect(page.locator('#teamArchiveError')).toContainText('仍有任务运行');
  await page.evaluate(()=>{window.archiveFail=false;});
  await page.locator('#teamArchiveSubmit').click();
  await expect(page.locator('.team-library .team-result')).toContainText('独立项目副本');
  const calls=await page.evaluate(()=>window.teamCalls.filter(c=>['download','archive_import'].includes(c.args.operation)));
  expect(calls.map(c=>c.args.operation)).toEqual(['download','archive_import','archive_import']);
  expect(calls[1].args.params.path).toBe('/Users/test/team-library/package.zip');
});

test('project import prefers main or the selected branch and still allows exact historical versions',async({page})=>{
  await setup(page);await archiveMocks(page);
  const main='r-'+'b'.repeat(32), feature='r-'+'c'.repeat(32), history='r-'+'a'.repeat(32);
  await page.evaluate(({main,feature,history})=>{
    const p=window.teamFixture.projects[0], base=p.revisions[0];
    p.revisions=[{...base,revision:feature,branch:'analysis',parents:[history],note:'分支新结果'},
      {...base,revision:main,branch:'main',parents:[history],note:'主分支更新'},base];
    p.branches=[{name:'analysis',heads:[feature]},{name:'main',heads:[main]}];p.heads=[feature,main];
  },{main,feature,history});
  await page.locator('#teamCheck').click();
  await expect(page.locator('.team-revision')).toHaveCount(3);
  await expect(page.locator('.team-revision').getByRole('button',{name:/导入/})).toHaveCount(0);
  const entry=page.locator('.team-project').getByRole('button',{name:'导入整个项目'});
  await expect(entry).toHaveCount(1);
  await entry.click();
  const version=page.locator('#teamImportRevision');
  await expect(version).toHaveValue(main);
  await page.locator('#teamArchiveCancel').click();
  await page.locator('[data-team-branch]').selectOption('analysis');
  await entry.click();
  await expect(version).toHaveValue(feature);
  await page.locator('#teamArchiveTrial').click();
  await expect(page.locator('#teamArchiveVerification')).toContainText('本机历史未修改');
  await version.selectOption(history);
  await expect(page.locator('#teamArchiveVerification')).toBeHidden();
  await page.locator('#teamArchiveSubmit').click();
  await expect(page.locator('.team-library .team-result')).toContainText('独立项目副本');
  const downloads=await page.evaluate(()=>window.teamCalls.filter(c=>c.args.operation==='download').map(c=>c.args.params.revision));
  expect(downloads).toEqual([feature,history]);
});

for (const parallel of [true,false]) {
  test(`project import requires exact selection for ${parallel?'parallel tips':'multiple branches without main'}`,async({page})=>{
    await setup(page);
    await page.evaluate(parallel=>{
      const p=window.teamFixture.projects[0], base=p.revisions[0], newer='r-'+'b'.repeat(32);
      const names=parallel?['main','main']:['analysis','figures'];
      p.revisions=[{...base,branch:names[0]},{...base,revision:newer,branch:names[1],note:'另一个版本'}];
      p.heads=[base.revision,newer];
      p.branches=parallel?[{name:'main',heads:p.heads}]:names.map((name,i)=>({name,heads:[p.heads[i]]}));
    },parallel);
    await page.locator('#teamCheck').click();
    await expect(page.locator('.team-revision')).toHaveCount(2);
    await page.getByRole('button',{name:'导入整个项目'}).click();
    const version=page.locator('#teamImportRevision');
    await expect(version).toHaveValue('');
    await expect(page.locator('#teamArchiveSubmit')).toBeDisabled();
    await expect(page.locator('#teamArchiveTrial')).toBeDisabled();
    await version.selectOption('r-'+'b'.repeat(32));
    await expect(page.locator('#teamArchiveSubmit')).toBeEnabled();
    expect(await page.evaluate(()=>window.teamCalls.some(c=>c.args.operation==='download'))).toBe(false);
  });
}

test('named branches filter revisions and publish only to selected branch',async({page})=>{
  await setup(page);
  await page.evaluate(()=>{
    const p=window.teamFixture.projects[0], base=p.revisions[0], revision='r-'+'b'.repeat(32);
    p.revisions.push({...base,revision,branch:'bob/sam',parents:[base.revision],note:'Bob 分支进展'});
    p.branches=[{name:'main',heads:[base.revision],has_update:false},{name:'bob/sam',heads:[revision],has_update:true}];
    p.heads=[base.revision,revision];p.acquired=[base.revision];
  });
  await page.locator('#teamCheck').click();
  await page.locator('[data-team-branch]').selectOption('bob/sam');
  await expect(page.locator('.team-revision:visible')).toHaveCount(1);
  await expect(page.locator('.team-revision:visible')).toContainText('Bob 分支进展');
  await page.locator('.team-revision:visible [data-team-download]').click();
  const download=await page.evaluate(()=>window.teamCalls.find(c=>c.args.operation==='download'));
  expect(download.args.params.revision).toBe('r-'+'b'.repeat(32));
  await page.locator('#teamPublish').click();
  await page.locator('#teamProject').selectOption('bamboo');
  await expect(page.locator('#teamBranch')).toHaveValue('bob/sam');
  await expect(page.locator('#teamMerge')).not.toBeVisible();
  await page.locator('#teamPath').fill('/Users/test/bob.zip');
  await page.locator('#teamNote').fill('继续 Bob 分支');
  await page.locator('#teamPublishSubmit').click();
  const pub=await page.evaluate(()=>window.teamCalls.find(c=>c.args.operation==='publish'));
  expect(pub.args.params).toMatchObject({branch:'bob/sam',expected_heads:['r-'+'b'.repeat(32)],base_revision:null});

  // A refreshed snapshot may no longer contain the previously selected branch.
  await page.evaluate(()=>{
    const p=window.teamFixture.projects[0];
    p.branches=p.branches.slice(0,1); p.revisions=p.revisions.slice(0,1); p.heads=p.branches[0].heads;
  });
  await page.locator('#teamCheck').click();
  await expect(page.locator('[data-team-branch]')).toHaveValue('');
  await expect(page.locator('.team-revision:visible')).toContainText('新增表达量分析');
});

test('new named branch requires a base and sends explicit lineage',async({page})=>{
  await setup(page);
  await page.locator('#teamPublish').click();
  await page.locator('#teamProject').selectOption('bamboo');
  await page.locator('#teamBranch').selectOption('__new__');
  await page.locator('#teamNewBranch').fill('alice/sam');
  await page.locator('#teamPath').fill('/Users/test/alice.zip');
  await page.locator('#teamNote').fill('独立继续分析');
  await page.locator('#teamPublishSubmit').click();
  expect(await page.evaluate(()=>window.teamCalls.some(c=>c.args.operation==='publish'))).toBe(false);
  await page.locator('#teamBase').selectOption('r-'+'a'.repeat(32));
  await page.locator('#teamPublishSubmit').click();
  const pub=await page.evaluate(()=>window.teamCalls.find(c=>c.args.operation==='publish'));
  expect(pub.args.params).toMatchObject({branch:'alice/sam',expected_heads:[],base_revision:'r-'+'a'.repeat(32)});
});
