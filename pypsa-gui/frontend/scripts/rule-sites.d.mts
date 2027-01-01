export type RuleSiteKind =
  | 'guard_false'
  | 'condition_flip'
  | 'comparison'
  | 'logical_swap'
  | 'logical_drop'
  | 'nullish_left'
  | 'throw_removed'
  | 'arithmetic_swap';

export interface RuleSite {
  /** One-based source line containing the mutation site. */
  line: number;
  kind: RuleSiteKind;
  /** UTF-16 code-unit offset in the original source, inclusive. */
  start: number;
  /** UTF-16 code-unit offset in the original source, exclusive. */
  end: number;
  /** Replacement text for source.slice(start, end). */
  text: string;
}

/** Find mutation sites on selected one-based lines without changing source. */
export declare function ruleSites(source: string, changedLines: readonly number[], filename?: string): RuleSite[];
