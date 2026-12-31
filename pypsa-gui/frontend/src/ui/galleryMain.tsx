// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { createRoot } from 'react-dom/client'
import '../index.css'
import { FrameGallery } from '../frame/FrameGallery'
import { Gallery } from './Gallery'

const asked = new URLSearchParams(window.location.search)
document.documentElement.dataset.theme = asked.get('theme') === 'dark' ? 'dark' : 'light'
const mode = asked.get('size') === 'expert' ? 'expert' : 'guided'
createRoot(document.getElementById('root')!).render(asked.get('part') === 'frame' ? <FrameGallery asked={asked} mode={mode} /> : <Gallery mode={mode} />)
