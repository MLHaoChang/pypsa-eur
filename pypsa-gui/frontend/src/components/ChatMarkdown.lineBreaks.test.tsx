import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import ChatMarkdown from './ChatMarkdown'

describe('ChatMarkdown lineBreaks', () => {
  const text = 'Scope line.\nFact one.\nFact two.'
  it('keeps lines apart for checked text', () => {
    const { container } = render(<ChatMarkdown lineBreaks>{text}</ChatMarkdown>)
    expect(container.querySelectorAll('br')).toHaveLength(2)
  })
  it('leaves ordinary text as one paragraph', () => {
    const { container } = render(<ChatMarkdown>{text}</ChatMarkdown>)
    expect(container.querySelectorAll('br')).toHaveLength(0)
  })
})
