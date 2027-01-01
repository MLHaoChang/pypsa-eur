// SPDX-License-Identifier: MIT
import { reportViewWords as w } from '../../../../texts/pages/reportView'

export const REPORT_TABLE_ROWS = 500

type ReportNode = {
  type: string
  tagName?: string
  value?: string
  properties?: Record<string, unknown>
  children?: ReportNode[]
}

function plain(node: ReportNode): string {
  return node.value ?? node.children?.map(plain).join('') ?? ''
}

function trimTable(table: ReportNode) {
  const body = table.children?.find(child => child.tagName === 'tbody')
  if (!body?.children) return 0
  let count = 0
  body.children = body.children.filter(child => child.tagName !== 'tr' || ++count <= REPORT_TABLE_ROWS)
  return Math.max(0, count - REPORT_TABLE_ROWS)
}

function decorate(node: ReportNode) {
  if (node.type === 'element') {
    if (node.tagName === 'h1' || node.tagName === 'h2') node.tagName = 'h3'
    if (node.tagName === 'mark') {
      const className = node.properties?.className
      if (Array.isArray(className) && className.includes('report-unverified')) {
        node.properties = { ...node.properties,
          className: [...className, 'ui-focus', 'bg-attention-tint', 'text-attention'],
          tabIndex: -1, ariaLabel: w.unverifiedLabel(plain(node)),
        }
      }
    }
  }
  if (node.children) {
    node.children = node.children.flatMap(child => {
      decorate(child)
      const remaining = child.type === 'element' && child.tagName === 'table' ? trimTable(child) : 0
      return remaining > 0 ? [child, { type: 'element', tagName: 'p', properties: {}, children: [{ type: 'text', value: w.rowsLeft(remaining) }] }] : [child]
    })
  }
}

/** Adjust presentation after safe Markdown parsing and the existing audit pass. */
export function rehypeReportReading() {
  return (tree: unknown) => decorate(tree as ReportNode)
}
