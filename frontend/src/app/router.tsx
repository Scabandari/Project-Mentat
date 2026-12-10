import { createBrowserRouter } from 'react-router'

import { ChapterPage } from '@/pages/ChapterPage'
import { DeckPage } from '@/pages/DeckPage'
import { LegacyDeckRedirect } from '@/pages/LegacyDeckRedirect'
import { PackPage } from '@/pages/PackPage'
import { StatsPage } from '@/pages/StatsPage'
import { StudyRoute } from '@/pages/StudyRoute'
import { TopicsPage } from '@/pages/TopicsPage'

export const router = createBrowserRouter([
  { path: '/', element: <TopicsPage /> },
  { path: '/t/:packSlug', element: <PackPage /> },
  { path: '/t/:packSlug/decks/:deckId', element: <DeckPage /> },
  { path: '/t/:packSlug/decks/:deckId/chapters/:sectionId', element: <ChapterPage /> },
  { path: '/decks/:deckId', element: <LegacyDeckRedirect /> },
  { path: '/stats', element: <StatsPage /> },
  { path: '/study/:sessionId', element: <StudyRoute /> },
])
