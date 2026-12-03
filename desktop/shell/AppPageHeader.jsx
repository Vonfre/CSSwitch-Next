// Adapted from CC Switch v4.0.46, src/components/shell/AppPageHeader.tsx (MIT).
// CSSwitch uses native window decorations. The Tauri title bar handles dragging.
export function AppPageHeader({ icon, title, subtitle, actions }) {
  return (
    <>
      <div className="page-heading">
        {icon && <span id="pageGlyph" aria-hidden="true">{icon}</span>}
        <div className="page-titles">
          <h1 id="pageTitle">{title}</h1>
          {subtitle}
        </div>
      </div>
      <div className="page-header-spacer" />
      {actions && <div className="top-actions">{actions}</div>}
    </>
  );
}
