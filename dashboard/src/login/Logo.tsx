// Stoop: a hawk in its dive, drawn as one arrowhead aimed at a red point.
export function Stoop({ ink = "#e8f0f6", shade = "#0b141d", size = 40 }: { ink?: string; shade?: string; size?: number }) {
  return (
    <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden="true" focusable="false">
      <path d="M24 3 43 38 24 29 5 38Z" fill={ink} />
      <path d="M24 3 24 29 5 38Z" fill={shade} opacity=".35" />
      <circle cx="24" cy="43" r="3" fill="#e0364f" />
    </svg>
  );
}

export function Wordmark({ className = "" }: { className?: string }) {
  return <span className={`wordmark ${className}`}><span>pager</span><b>hawk</b></span>;
}
