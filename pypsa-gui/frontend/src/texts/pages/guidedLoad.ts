export const guidedLoadText = {
  criticalUnavailable: 'Critical share per year is not stored for a native load. This value is unavailable here.',
  waitUnavailable: 'Wait duration and load order are not stored for a native load. These values are unavailable here.',
  viewOnly: 'This project is view only. Load changes are unavailable.',
  pending: 'A load request is still in progress.',
  stale: 'This project or load changed. Refresh before editing it.',
  saveFailed: 'Could not save this load.',
  removeFailed: 'Could not remove this load.',
  noNameChange: 'Enter a different load name.',
  dependenciesUnavailable: 'Dependency information is unavailable. Removing this load may affect other project data.',
  noKnownDependents: 'No dependents were found in the checked project data.',
  knownDependents: (names: readonly string[]) => `This load is used by: ${names.join(', ')}.`,
  removalQuestion: (name: string) => `Remove ${name}?`,
}
