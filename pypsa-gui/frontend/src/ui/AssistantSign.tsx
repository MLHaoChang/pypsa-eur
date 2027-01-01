// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** 60 points spread evenly over a ball, seen from the front. */
const DOTS = Array.from({ length: 60 }, (_, i) => {
  const y = 1 - (2 * i + 1) / 60
  const turn = i * Math.PI * (3 - Math.sqrt(5))
  const ring = Math.sqrt(1 - y * y)
  return { x: 50 + 44 * ring * Math.cos(turn), y: 50 + 44 * y, near: ring * Math.sin(turn) }
})

/** The dotted ball that stands for the assistant. */
export function AssistantSign() {
  return (
    <svg aria-hidden className="size-7 flex-none fill-chosen" viewBox="0 0 100 100">
      {DOTS.map(d => <circle cx={d.x} cy={d.y} key={d.y} opacity={0.65 + 0.35 * d.near} r={3 + d.near} />)}
    </svg>
  )
}
