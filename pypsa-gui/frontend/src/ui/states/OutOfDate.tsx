import type { OutOfDateProps } from '../contracts'
export function OutOfDate({ changed }: OutOfDateProps) { return <p>✓ {changed.join(", ")}</p> }
