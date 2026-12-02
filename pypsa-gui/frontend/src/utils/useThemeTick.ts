import { useUIStore } from '../store/uiStore'

/** Subscribe a component to the theme so it repaints when the toggle flips. */
export function useThemeTick(): string {
  return useUIStore(s => s.theme)
}
