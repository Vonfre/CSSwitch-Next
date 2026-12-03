// Adapted from CC Switch v4.0.46, src/components/shell/Sidebar.tsx (MIT).
import { SegmentedControl } from './SegmentedControl';

const scienceModes = [
  { value: 'official', label: '官方账号', icon: 'fingerprint' },
  { value: 'proxy', label: '第三方 API', icon: 'cable' },
];

const modePages = [
  { view: 'subscriptions', scope: 'official', label: '订阅账号', icon: 'users-round' },
  { view: 'environment', scope: 'official', label: '环境检测', icon: 'shield-check' },
  { view: 'workbench', scope: 'proxy', label: '提供商', icon: 'plug-zap' },
  { view: 'mcp', scope: 'proxy', label: 'MCP 管理', icon: 'network' },
];
const sharedPages = [
  { view: 'sessions', label: '本机会话', icon: 'history' },
  { view: 'team', label: '团队会话库', icon: 'library' },
  { view: 'skills', label: 'Skills 管理', icon: 'book-open' },
  { view: 'logs', label: '运行日志', icon: 'terminal' },
];

function SidebarTopBar() {
  return (
    <div className="brand">
      <img src="./assets/app-icon.png" alt="" draggable={false} width="22" height="22" />
      <span className="sidebar-brand-name">CSSwitch Next</span>
      <button type="button" id="sidebarToggle" className="icon-btn sidebar-collapse"
        aria-label="收起导航" aria-controls="shellDirectory" aria-expanded="true" title="收起导航">
        <i data-lucide="chevrons-left" aria-hidden="true" />
      </button>
    </div>
  );
}

function NavItem({ view, scope, label, icon }) {
  return (
    <button type="button" className="nav-item" data-view={view} data-scope={scope}
      hidden={Boolean(scope)} aria-label={label} title={label}>
      <i data-lucide={icon} aria-hidden="true" />
      <span className="nav-label">{label}</span>
    </button>
  );
}

export function Sidebar() {
  return (
    <>
      <a href="#main-content" className="skip-link">跳至主要内容</a>
      <SidebarTopBar />
      <nav id="shellDirectory" className="sidebar-directory" aria-label="导航">
        <div className="sidebar-mode-picker">
          <div className="sidebar-section" aria-hidden="true">模式切换</div>
          <SegmentedControl label="Science 运行模式" items={scienceModes} />
        </div>
        <div role="group" className="sidebar-group sidebar-mode" aria-labelledby="modeSection">
          <div id="modeSection" className="sidebar-section">Claude Science</div>
          {modePages.map(page => <NavItem key={page.view} {...page} />)}
        </div>
        <div role="group" className="sidebar-group sidebar-shared" aria-label="共享工作区">
          <div className="sidebar-section" aria-hidden="true">共享工作区</div>
          {sharedPages.map(page => <NavItem key={page.view} {...page} />)}
        </div>
        <div className="sidebar-group sidebar-footer">
          <div className="sidebar-footer-actions">
            <NavItem view="settings" label="设置" icon="settings-2" />
            <button type="button" className="icon-btn" id="quitBtn" title="退出应用" aria-label="退出应用">
              <i data-lucide="log-out" aria-hidden="true" />
            </button>
          </div>
          <small id="appVersion" aria-label="应用版本" />
        </div>
      </nav>
    </>
  );
}
