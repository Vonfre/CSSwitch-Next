import { test, expect } from '@playwright/test';

const nav = (page, view) => page.locator(`#shellSidebar button[data-view="${view}"]`);
const mode = (page, value) => page.locator(`#shellSidebar button[data-mode="${value}"]`);

async function tabTo(page, control) {
  const limit = await page.locator('a[href], button, input, select, [tabindex="0"]').count() + 2;
  for (let i = 0; i < limit; i++) {
    await page.keyboard.press('Tab');
    if (await control.evaluate(el => el === document.activeElement)) return;
  }
  await expect(control).toBeFocused();
}

async function checkSessionNavigation(page) {
  for (const [view, label, content] of [
    ['sessions', '本机会话', '.session-browser'],
    ['team', '团队会话库', '.team-library'],
  ]) {
    const button = nav(page, view);
    await expect(button).toBeVisible();
    await expect(button).toHaveAccessibleName(label);
    await button.click();
    await expect(button).toHaveAttribute('aria-current', 'page');
    await expect(page.locator('#content').locator(content)).toBeVisible();
    await expect(page.locator('main [data-session-tab]')).toHaveCount(0);
    await expect(page.locator('main').getByRole('button', { name: /^(本机会话|团队会话库)$/ })).toHaveCount(0);
  }
}

test('the single sidebar mode switch opens each workspace and restores its scoped navigation', async ({ page }) => {
  await page.setViewportSize({ width: 1200, height: 740 });
  await page.goto('/');
  await expect(page.locator('.mode-switch')).toHaveCount(1);
  await expect(page.locator('#shellSidebar .mode-switch button[data-mode]')).toHaveCount(2);
  await expect(page.locator('button[data-mode]')).toHaveCount(2);
  await expect(page.locator('main .mode-switch, main button[data-mode]')).toHaveCount(0);
  await expect(mode(page, 'proxy')).toHaveAttribute('aria-pressed', 'true');
  await expect(nav(page, 'workbench')).toHaveAttribute('aria-current', 'page');
  await checkSessionNavigation(page);
  await mode(page, 'official').click();
  await expect(mode(page, 'official')).toHaveAttribute('aria-pressed', 'true');
  await expect(mode(page, 'proxy')).toHaveAttribute('aria-pressed', 'false');
  await expect(nav(page, 'subscriptions')).toHaveAttribute('aria-current', 'page');
  await expect(nav(page, 'workbench')).toBeHidden();
  await expect(page.locator('#officialBtn')).toBeVisible();
  await checkSessionNavigation(page);
  await nav(page, 'environment').click();
  await expect(page.locator('#environmentPanel')).toBeVisible();
  await mode(page, 'proxy').click();
  await expect(mode(page, 'proxy')).toHaveAttribute('aria-pressed', 'true');
  await expect(mode(page, 'official')).toHaveAttribute('aria-pressed', 'false');
  await expect(page.locator('#pageTitle')).toHaveText('提供商');
  await expect(nav(page, 'workbench')).toHaveAttribute('aria-current', 'page');
  await expect(nav(page, 'subscriptions')).toBeHidden();
  await expect(nav(page, 'environment')).toBeHidden();
  await expect(page.locator('#environmentPanel')).toHaveCount(0);
  await expect(page.locator('#environmentBadge')).toBeHidden();
  await expect(page.locator('#environmentAlert')).toBeHidden();
  await expect(page.locator('#officialBtn')).toBeHidden();
});

test('collapsed desktop navigation keeps named controls and keyboard access across reloads', async ({ page }) => {
  await page.setViewportSize({ width: 1200, height: 740 });
  await page.goto('/');
  const toggle = page.locator('#sidebarToggle');
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  const sidebar = page.locator('#shellSidebar');
  const expandedWidth = (await sidebar.boundingBox()).width;
  await toggle.focus();
  await page.keyboard.press('Enter');
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await expect.poll(async () => (await sidebar.boundingBox()).width).toBeLessThan(expandedWidth);
  await page.reload();
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await toggle.focus();
  for (const [value, label, home] of [['official', '官方账号', 'subscriptions'], ['proxy', '第三方 API', 'workbench']]) {
    const button = mode(page, value);
    await expect(button).toHaveAccessibleName(label);
    await tabTo(page, button);
    await page.keyboard.press('Enter');
    await expect(button).toHaveAttribute('aria-pressed', 'true');
    await expect(nav(page, home)).toHaveAttribute('aria-current', 'page');
  }
  const settings = sidebar.getByRole('button', { name: '设置', exact: true });
  await expect(settings).toHaveCount(1);
  await tabTo(page, settings);
  await page.keyboard.press('Enter');
  await expect(page.locator('#pageTitle')).toHaveText('设置');
  await expect(settings).toHaveAttribute('aria-current', 'page');
  await toggle.focus();
  await page.keyboard.press('Space');
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
});

test('360 and 768 layouts scroll inside the shell and can open and close a conversation', async ({ page }) => {
  await page.addInitScript(() => {
    window.__TAURI__ = { core: { invoke: async (cmd, args = {}) => {
      if (cmd === 'get_config') return { mode: 'proxy', provider: '', connections: [], sandbox_port: 8991, proxy_port: 18992 };
      if (cmd === 'status') return { proxy: 'amber', sandbox: 'amber' };
      if (cmd === 'diagnostics') return {};
      if (cmd === 'app_version') return 'test';
      if (cmd === 'check_update') return { available: false };
      if (cmd === 'workspace_manage' && args.operation === 'sessions_list') {
        return { sessions: [{ key: 'local:layout', id: 'layout', title: '布局测试会话', project_name: '测试项目', org: 'local', messages: 1 }] };
      }
      if (cmd === 'workspace_manage' && args.operation === 'session_messages') {
        return { total: 1, messages: [{ idx: 0, role: 'user', text: '测试消息' }], has_more: false };
      }
      throw new Error(`Unexpected command ${cmd}`);
    } } };
  });
  for (const width of [360, 768]) {
    await page.setViewportSize({ width, height: 540 });
    await page.goto('/');
    await expect(nav(page, 'workbench')).toHaveAttribute('aria-current', 'page');
    const sidebar = page.locator('#shellSidebar');
    expect(await sidebar.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
    for (const value of ['official', 'proxy']) {
      const button = mode(page, value);
      await expect(button).toBeVisible();
      await button.scrollIntoViewIfNeeded();
      const side = await sidebar.boundingBox(), rect = await button.boundingBox();
      expect(rect.x).toBeGreaterThanOrEqual(side.x - 1);
      expect(rect.x + rect.width).toBeLessThanOrEqual(side.x + side.width + 1);
    }
    const settings = nav(page, 'settings');
    if (width === 360) {
      const directory = page.locator('#shellSidebar .sidebar-directory');
      expect(await directory.evaluate(el => el.scrollWidth > el.clientWidth)).toBe(true);
      await settings.scrollIntoViewIfNeeded();
      await expect.poll(() => directory.evaluate(el => el.scrollLeft)).toBeGreaterThan(0);
    }
    await settings.click();
    await expect(page.locator('#pageTitle')).toHaveText('设置');
    await page.locator('.settings-advanced summary').click();
    await expect(page.locator('.settings-advanced')).toHaveAttribute('open', '');
    const scroller = page.locator('#main-content');
    await page.locator('#environmentCard').scrollIntoViewIfNeeded();
    const dims = await scroller.evaluate(el => ({
      offset: el.scrollTop, viewport: innerWidth, outer: document.documentElement.scrollWidth,
      documentOffset: window.scrollY, content: el.scrollWidth, available: el.clientWidth,
    }));
    expect(dims.offset).toBeGreaterThan(0);
    expect(dims.documentOffset).toBe(0);
    expect(dims.outer).toBeLessThanOrEqual(dims.viewport);
    expect(dims.content).toBeLessThanOrEqual(dims.available + 1);
    await nav(page, 'sessions').click();
    await expect.poll(() => scroller.evaluate(el => el.scrollTop)).toBe(0);
    await page.getByRole('button', { name: '查看 布局测试会话', exact: true }).click();
    await expect(page.locator('#sessionReader')).toContainText('测试消息');
    await expect(page.locator('#shellSidebar')).toBeHidden();
    await expect(page.locator('#shellHeader')).toBeHidden();
    const reader = await page.locator('#sessionReader').boundingBox();
    expect(reader.width).toBeGreaterThanOrEqual(width - 2);
    expect(reader.width).toBeLessThanOrEqual(width + 1);
    await page.getByRole('button', { name: '关闭会话阅读' }).click();
    await expect(nav(page, 'sessions')).toBeVisible();
    await expect(nav(page, 'sessions')).toHaveAttribute('aria-current', 'page');
  }
});
