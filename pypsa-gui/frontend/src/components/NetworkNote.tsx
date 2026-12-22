// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
//
// SPDX-License-Identifier: MIT

// RELIABILITY-NETWORK-1, step 1: what a reliability result says about the site's
// internal network. The backend words it (`services/adequacy/network_note.py`);
// nothing here rebuilds a sentence, and a result without the text shows no line.
export default function NetworkNote({ text, testId }: { text?: string | null; testId: string }) {
  if (!text) return null
  return <p className="text-[10px] text-muted" data-testid={testId}>{text}</p>
}
