// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { projectsApi } from '../../../api/projects'
import { getPostLoginPath } from '../../../auth/resume'
import { MainButton } from '../../../ui/Button'
import { Heading } from '../../../ui/Heading'
import { isRootProject, sortProjectsByRecency } from '../../projectsHome'

export function ProjectsPage({ onNew }: { onNew: () => void }) {
  const { data = [] } = useQuery({ queryKey: ['projects'], queryFn: projectsApi.list })
  return (
    <section>
      <Heading level={1} text="Your projects" aside={<MainButton label="New project" onClick={onNew} />} />
      <ul>{sortProjectsByRecency(data.filter(isRootProject)).map(project => (
        <li key={project.id ?? project.name}>
          <Link to={getPostLoginPath(project.id ?? project.name)} aria-label={`Open ${project.name}`}>{project.name}</Link>
        </li>
      ))}</ul>
    </section>
  )
}
