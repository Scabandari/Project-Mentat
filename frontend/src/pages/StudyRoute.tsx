import { useParams } from 'react-router'

import { StudyPage } from './StudyPage'

/** Remount per session so local state never leaks from one session into the next (a retake). */
export function StudyRoute() {
  const { sessionId } = useParams()
  return <StudyPage key={sessionId} />
}
