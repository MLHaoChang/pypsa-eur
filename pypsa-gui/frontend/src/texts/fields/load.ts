export const loadFields = {
  name: 'Load name',
  bus: 'Bus',
  nativeLoad: 'Native load',
  saveName: 'Save name',
  remove: 'Remove this load',
  cancel: 'Keep this load',
  close: 'Close load',
  peakLoad: (value: number | null | undefined) => value == null ? 'Peak load not set' : `Peak load ${value} MW`,
}
