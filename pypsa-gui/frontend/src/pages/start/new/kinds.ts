// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { Bolt, Building2, Container, Factory, HardHat, Server, Truck, Wind } from 'lucide-react'
import { TEMPLATES } from '../../../layout/NewProjectWizard'
import { startNewText as text } from '../../../texts/pages/startNew'
import { DC_TEMPLATES, dcLoadBody, initialDcDraft } from '../../hubDesign/dcLoadForm'
import type { StartRequest } from './useStartCreation'

export type SiteKind = keyof typeof text.kinds
type Template = typeof TEMPLATES[number]
export type TemplateId = Template['id']

const kinds = [
  { id: 'dataCentre', example: 'eh_datacenter', icon: Server },
  { id: 'port', icon: Container },
  { id: 'industrial', icon: Factory },
  { id: 'hydrogen', example: 'eh_h2_hub', icon: Bolt },
  { id: 'island', example: 'eh_microgrid', icon: Building2 },
  { id: 'mining', example: 'eh_concentrator_staged', icon: HardHat },
  { id: 'renewables', example: 'eh_ipp_hybrid', icon: Wind },
  { id: 'trucks', icon: Truck },
] as const satisfies readonly { id: SiteKind; icon: typeof Server; example?: TemplateId }[]

export function readyExample(id: SiteKind) {
  const choice = kinds.find(item => item.id === id)
  if (choice && 'example' in choice) return TEMPLATES.find(item => item.id === choice.example && item.available)
}

export const siteKinds = kinds.map(({ id, icon }) => ({
  id, icon, title: text.kinds[id][0], description: text.kinds[id][1], example: readyExample(id),
}))

const classicIds: readonly TemplateId[] = ['3bus', 'ieee14', 'ieee39', 'belgium']
export const classicNetworks = classicIds.flatMap(id => TEMPLATES.filter(template => template.id === id && template.available))

export function exampleRequest(template: TemplateId, name: string): StartRequest {
  return DC_TEMPLATES.includes(template)
    ? { name, templateId: template, params: dcLoadBody(initialDcDraft(template === 'eh_datacenter_staged'), template) }
    : { name, templateId: template }
}
