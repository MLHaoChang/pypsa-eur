// Styled markdown renderer for assistant chat messages.
//
// The chatbot emits rich GitHub-flavored markdown (tables, **bold**, ## headers,
// bullet/numbered lists, `code`). Rendered as raw text it collapses into a wall
// of literal `*`/`|`/`#` symbols (newlines also collapse without pre-wrap), which
// is hard to read. This wraps react-markdown + remark-gfm with the app's dark-
// theme Tailwind tokens, kept compact for the narrow chat side-panel.
//
// react-markdown v10 passes a `node` prop to every component override; it must be
// destructured OUT before spreading the rest onto the DOM element (otherwise
// React warns about an unknown `node` attribute).
import { useCallback, useState, type ReactNode } from 'react'
import Markdown, { defaultUrlTransform } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { Components, Options } from 'react-markdown'
import { extractCopyText } from '../utils/chatUi'
import { guideLinkId } from '../catalogue/guideLink'
import { approvedChatHref } from '../utils/chatLinks'
import { openGuide } from '../catalogue/guideStore'
import { displayPlainNames } from '../catalogue/displayPlainNames'

// Models occasionally include this label inside a Markdown destination rather
// than outside the link. Repair only a complete authenticated artifact route;
// all other destinations retain react-markdown's normal URL safety checks.
// A Parameter guide link (`guide:<id>`, exactly the shared pattern) is kept for
// the link renderer below, which opens it in the guide drawer.
function artifactUrlTransform(url: string, key: string): string {
  if (key === 'href') {
    if (guideLinkId(url)) return url
    try {
      const match = /^authenticated download link:\s*(\/api\/projects\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/uploads\/[0-9a-f]{16}\/blob)$/i.exec(decodeURI(url))
      if (match) return defaultUrlTransform(match[1])
    } catch {
      // Malformed percent escapes are handled by the default transform below.
    }
  }
  return defaultUrlTransform(url)
}

function CodeBlockPre({ children, ...rest }: { children?: ReactNode } & Record<string, unknown>) {
  const [copied, setCopied] = useState(false)
  const onCopy = useCallback(async () => {
    const text = extractCopyText(children)
    if (!text) return
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    } catch {
      // Clipboard may be denied; leave UI unchanged.
    }
  }, [children])

  return (
    <div className="relative my-1.5 group">
      <pre className="p-2 pr-14 rounded bg-bg-2 overflow-x-auto text-[12px]" {...rest}>
        {children}
      </pre>
      <button
        type="button"
        className="absolute top-1.5 right-1.5 px-1.5 py-0.5 text-[10px] rounded border border-border bg-bg/90 text-muted hover:text-text opacity-80 group-hover:opacity-100"
        onClick={onCopy}
        data-testid="chat-code-copy"
        aria-label="Copy code"
      >
        {copied ? 'Copied' : 'Copy'}
      </button>
    </div>
  )
}

// Assistant-assurance 06 (A5.3): a link in assistant prose is followed only when it
// stays in the app: a guide link (a button below) or one of the app's own download
// and evidence routes (`approvedChatHref`, the one link seam). Any other
// destination (another site, mail, a script or data URL, a protocol-relative URL,
// another in-app path) is
// shown as plain, selectable text in the sentence colour, with the address beside
// any differing link text, so injected link text cannot hide where it points (UX 31).
function urlAsText(href: unknown, children: ReactNode) {
  const text = extractCopyText(children)
  const shown = typeof href === 'string' && href !== '' && href !== text ? ` (${href})` : ''
  return <span className="text-text select-text" data-testid="chat-link-as-text">{children}{shown}</span>
}

const components: Components = {
  h1: ({ node, ...p }) => <h1 className="text-[15px] font-semibold text-text mt-3 mb-1.5 first:mt-0" {...p} />,
  h2: ({ node, ...p }) => <h2 className="text-[14px] font-semibold text-text mt-3 mb-1.5 first:mt-0" {...p} />,
  h3: ({ node, ...p }) => <h3 className="text-[13px] font-semibold text-text mt-2.5 mb-1 first:mt-0" {...p} />,
  h4: ({ node, ...p }) => <h4 className="text-[12.5px] font-semibold text-muted mt-2 mb-1 first:mt-0" {...p} />,
  p:  ({ node, ...p }) => <p className="my-1.5 leading-relaxed first:mt-0 last:mb-0" {...p} />,
  strong: ({ node, ...p }) => <strong className="font-semibold text-text" {...p} />,
  em: ({ node, ...p }) => <em className="italic" {...p} />,
  ul: ({ node, ...p }) => <ul className="my-1.5 ml-4 list-disc space-y-0.5 marker:text-muted" {...p} />,
  ol: ({ node, ...p }) => <ol className="my-1.5 ml-4 list-decimal space-y-0.5 marker:text-muted" {...p} />,
  li: ({ node, ...p }) => <li className="leading-relaxed" {...p} />,
  a:  ({ node, ...p }) => (guideLinkId(p.href)
    // In-app: a button, not a link; the click re-checks the id with the same pattern.
    ? <button type="button" className="text-accent underline hover:no-underline"
        onClick={e => { const id = guideLinkId(p.href); if (id) openGuide(id, e.currentTarget) }}>{p.children}</button>
    : (() => {
      const href = approvedChatHref(p.href)
      return href
        ? <a className="text-accent underline hover:no-underline" target="_blank" rel="noreferrer" href={href}>{p.children}</a>
        : urlAsText(p.href, p.children)
    })()),
  // An image is never fetched from assistant text: its alt text stands in.
  img: ({ node, alt }) => <span className="text-muted" data-testid="chat-image-as-text">{alt ? `[image: ${alt}]` : '[image]'}</span>,
  hr: ({ node, ...p }) => <hr className="my-2 border-border" {...p} />,
  blockquote: ({ node, ...p }) => <blockquote className="my-1.5 border-l-2 border-border pl-2 text-muted" {...p} />,
  // v10 dropped the `inline` prop — inline code has no `language-*` class, fenced
  // blocks do. Style the two differently (chip vs block) off that signal.
  code: ({ node, className, children, ...rest }) => {
    const isBlock = String(className ?? '').includes('language-')
    return isBlock
      ? <code className={'font-mono text-[12px] ' + (className ?? '')} {...rest}>{children}</code>
      : <code className="px-1 py-0.5 rounded bg-bg-3 text-[12px] font-mono text-text" {...rest}>{children}</code>
  },
  pre: ({ node, ...p }) => <CodeBlockPre {...p} />,
  table: ({ node, ...p }) => (
    <div className="my-2 overflow-x-auto">
      <table className="w-full border-collapse text-[12px]" {...p} />
    </div>
  ),
  th: ({ node, ...p }) => <th className="border border-border bg-bg-2 px-2 py-1 text-left font-semibold text-text" {...p} />,
  td: ({ node, ...p }) => <td className="border border-border px-2 py-1 align-top" {...p} />,
}

// The report viewer keeps its earlier link and image rendering (its prose is a
// report the user exports, not a chat reply).
const { img: _chatImg, ...shared } = components
const reportComponents: Components = {
  ...shared,
  a: ({ node, ...p }) => (guideLinkId(p.href)
    ? <button type="button" className="text-accent underline hover:no-underline"
        onClick={e => { const id = guideLinkId(p.href); if (id) openGuide(id, e.currentTarget) }}>{p.children}</button>
    : <a className="text-accent underline hover:no-underline" target="_blank" rel="noreferrer" {...p} />),
}

// A checked answer is one sentence group per line, joined with "\n" (hashed as
// built). Markdown folds a lone newline into a space; this plugin turns it into
// a line break at render time, so the approved text and its hash stay as stored.
type MdNode = { type: string; value?: string; children?: MdNode[] }
function remarkLineBreaks() {
  const walk = (node: MdNode) => {
    if (!node.children) return
    const out: MdNode[] = []
    for (const child of node.children) {
      if (child.type !== 'text' || !child.value?.includes('\n')) { walk(child); out.push(child); continue }
      child.value.split('\n').forEach((part, i) => {
        if (i > 0) out.push({ type: 'break' })
        if (part) out.push({ type: 'text', value: part })
      })
    }
    node.children = out
  }
  return (tree: MdNode) => walk(tree)
}

// `rehypePlugins` is optional and off by default: the report viewer passes
// `rehypeMarkUnverified` so audited numbers get their `<mark>` inside the
// rendered prose (pages/reports/highlightUnverified.ts); chat passes nothing.
// `plainNames`: the text is an assistant reply; its backticked model names are
// shown as plain names (expert-catalogue spec §7.3), except one the user's
// message (`userText`) named. Display only: `children` is not changed.
export default function ChatMarkdown({
  children, rehypePlugins, externalLinks = 'text', plainNames, lineBreaks = false,
}: { children: string; lineBreaks?: boolean; rehypePlugins?: Options['rehypePlugins']; externalLinks?: 'text' | 'link'; plainNames?: { userText?: string } }) {
  return (
    <div className="chat-markdown break-words">
      <Markdown remarkPlugins={lineBreaks ? [remarkGfm, remarkLineBreaks] : [remarkGfm]} rehypePlugins={rehypePlugins ?? undefined} components={externalLinks === 'link' ? reportComponents : components} urlTransform={artifactUrlTransform}>
        {plainNames ? displayPlainNames(children, plainNames) : children}
      </Markdown>
    </div>
  )
}
