/** The app's mark, the same one the sign-in page draws (`login.html`, `.mark .dot`). */
export function BrandMark({ size, className = '' }: { size: number; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={`grid shrink-0 place-items-center font-black leading-none ${className}`}
      style={{
        width: size,
        height: size,
        borderRadius: Math.round(size / 3),
        fontSize: Math.round(size * 0.45),
        color: 'var(--brand-on-accent)',
        background: 'linear-gradient(140deg,var(--brand-accent),var(--brand-accent-deeper) 70%)',
      }}
    >
      G
    </span>
  )
}
