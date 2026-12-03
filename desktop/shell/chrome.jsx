import { renderToStaticMarkup } from 'react-dom/server';
import { Sidebar } from './Sidebar';
import { AppPageHeader } from './AppPageHeader';

function HeaderActions() {
  return (
    <>
      <button type="button" className="btn" id="environmentBadge" hidden />
      <button type="button" className="btn" id="updateBadge" hidden />
      <button type="button" className="btn" id="teamBadge" hidden />
      <span id="previewLabel" className="badge" hidden>浏览器预览</span>
      <button type="button" className="icon-btn" id="themeBtn" title="切换深浅主题" aria-label="切换深浅主题">
        <i data-lucide="sun-moon" aria-hidden="true" />
      </button>
      <button type="button" className="icon-btn" id="refreshBtn" title="刷新状态" aria-label="刷新状态">
        <i data-lucide="refresh-cw" aria-hidden="true" />
      </button>
      <button type="button" className="btn primary" id="officialBtn" hidden>
        <i data-lucide="external-link" aria-hidden="true" />打开官方 Science
      </button>
    </>
  );
}

export function renderChrome() {
  return {
    shellSidebar: renderToStaticMarkup(<Sidebar />),
    shellHeader: renderToStaticMarkup(
      <AppPageHeader icon={<i data-lucide="flask-conical" />} title="Claude Science"
        subtitle={<p id="pageDescription" />} actions={<HeaderActions />} />
    ),
  };
}
