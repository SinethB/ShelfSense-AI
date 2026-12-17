/** Four tiles with grout between them; one runs low. */
export function BrandMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 28 28" className={className} aria-hidden>
      <rect x="1" y="1" width="12" height="12" rx="2" fill="#edf0ee" />
      <rect x="15" y="1" width="12" height="12" rx="2" fill="#edf0ee" />
      <rect x="1" y="15" width="12" height="12" rx="2" fill="#edf0ee" />
      <rect x="15" y="15" width="12" height="12" rx="2" fill="#e0a434" />
    </svg>
  );
}
