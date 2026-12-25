// What is typed in the goal of the integrated design follows its project, and belongs to the user who typed it.
import { beforeEach, expect, it } from 'vitest'
import { QueryClient } from '@tanstack/react-query'
import { dropUserScopedQueries } from '../auth/AuthProvider'
import { useDesignGoalStore } from './designGoalStore'
import { useUIStore } from './uiStore'

const typed = { rows: { a: { value: '7' } } }
const edits = () => useDesignGoalStore.getState().edits
beforeEach(() => useDesignGoalStore.setState({ edits: { Old: typed, Other: typed }, request: null }))

it('moves with a renamed project', () => {
  useUIStore.getState().renameProject('Old', 'New')
  expect(edits()).toEqual({ New: typed, Other: typed })
})

it('goes with a deleted project, so that the next of its name starts without it', () => {
  useDesignGoalStore.getState().drop(['Old', 'Never typed in'])
  expect(edits()).toEqual({ Other: typed })
})

it('goes when another user signs in', () => {
  useDesignGoalStore.getState().ask('a')
  dropUserScopedQueries(new QueryClient())
  expect([edits(), useDesignGoalStore.getState().request]).toEqual([{}, null])
})
