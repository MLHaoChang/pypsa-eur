import type { CalculatingProps } from '../contracts'
export function Calculating({ timeLeft }: CalculatingProps) { return <p>{timeLeft ?? '0 minutes left'}</p> }
