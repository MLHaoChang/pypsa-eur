Status: ready-for-agent

# The destructive button in ConfirmDialog is hard to read

`pypsa-gui/frontend/src/components/ConfirmDialog.tsx:36` puts `text-on-accent` on `bg-red-600`. WCAG AA needs 4.5:1 for this 12 px text. Calculated by UX (59) on 2026-12-22, not measured on screen:

- dark mode, near-black on `red-600`: about 4.1:1
- light mode on hover, white on `red-500`: about 3.8:1

## Acceptance

- [ ] A danger colour pair, normal and hover, passes 4.5:1 in both themes
- [ ] `theme.contrast.test.ts` covers it

Other destructive buttons with the same classes take the same pair. Start after #3049 merges: it changes the dialogs.
