// Adapted from CC Switch v4.0.46, src/components/ui/segmented-control.tsx (MIT).
export function SegmentedControl({ items, value, label }) {
  return (
    <div role="group" aria-label={label} className="mode-switch">
      <span aria-hidden="true" className="segment-thumb" />
      {items.map(item => (
        <button key={item.value} type="button" data-mode={item.value}
          aria-label={item.label} title={item.label} aria-pressed={item.value === value} disabled={item.disabled}>
          {item.icon && <i data-lucide={item.icon} aria-hidden="true" />}
          <span className="mode-label">{item.label}</span>
        </button>
      ))}
    </div>
  );
}
