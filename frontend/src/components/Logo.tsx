/**
 * Emudoc's mark: a page that is also an emu's head, its folded corner the beak (emudoc-logo-kit).
 * The kit's small mark, its favicon's (no text line, a larger eye), drawn here rather than as
 * `/favicon.svg` so that it follows the app's theme: the page takes the text's colour and the eye
 * is cut through it. The beak is the kit's orange Beak in either theme.
 */
export function Logo({ className }: { className?: string }) {
  return (
    <svg viewBox="12 8 48 48" className={className} aria-hidden="true">
      <path fill="currentColor" fillRule="evenodd" d="M14 48 V26 Q14 16 24 16 H38 L46 24 V48 Z M39.6 27 A4.6 4.6 0 1 0 30.4 27 A4.6 4.6 0 1 0 39.6 27 Z" />
      <path fill="#F2702A" d="M38 16 L58 24 L46 28 Z" />
    </svg>
  )
}
