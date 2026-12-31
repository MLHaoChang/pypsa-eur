// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { createRoot } from 'react-dom/client'
import '../index.css'
import { Gallery } from './Gallery'

const asked = new URLSearchParams(window.location.search)
document.documentElement.dataset.theme = asked.get('theme') === 'dark' ? 'dark' : 'light'
createRoot(document.getElementById('root')!).render(<Gallery mode={asked.get('size') === 'expert' ? 'expert' : 'guided'} />)
