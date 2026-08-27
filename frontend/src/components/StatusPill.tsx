const LABELS: Record<string, string> = {
  success: 'Success',
  failed: 'Failed',
  running: 'Running',
};

// Icon (dot) + label, never color alone — dataviz skill's status-color rule.
export function StatusPill({ status }: { status: string }) {
  const known = status in LABELS;
  return (
    <span className={`status-pill${known ? ` status-pill--${status}` : ''}`}>
      {known ? LABELS[status] : status}
    </span>
  );
}
