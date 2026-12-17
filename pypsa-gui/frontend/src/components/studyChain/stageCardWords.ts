// Guided's plain-language card for four study-chain stages (DC 36 PR2). The title is the question the
// stage answers; the sentence says what to expect. The status, "Next", "Assumed" chip and the opener
// stay the stage record's and the stepper's: this file words no state.
export interface StageCardWords { title: string, sentence: string }

export const STAGE_CARD_WORDS: Record<string, StageCardWords> = {
  time_base: {
    title: 'How the year is represented',
    sentence: 'The study runs on a set of representative days instead of all 365. This is how many, and how closely they match the real year.',
  },
  ram: {
    title: 'Where it can fail',
    sentence: 'How often the site keeps its power on, against the target, and which single parts it depends on most.',
  },
  dispatch: {
    title: 'Normal day, bad day',
    sentence: 'How the plant runs hour by hour on an ordinary day and when something trips.',
  },
  dynamics: {
    title: 'Checks in PSS/E and PSCAD',
    sentence: 'Download the case, run it in your own tool, then upload the result to get a verdict.',
  },
}
