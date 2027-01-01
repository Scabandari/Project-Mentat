import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'

import { Markdown } from './Markdown'

it('renders images, including inside tables', () => {
  render(
    <Markdown>
      {
        '![Road sign](https://example.com/a.png)\n\n| Sign |\n|---|\n| ![Yield](https://example.com/b.png) |'
      }
    </Markdown>,
  )
  expect(screen.getByAltText('Road sign')).toHaveAttribute('src', 'https://example.com/a.png')
  expect(screen.getByAltText('Yield')).toHaveAttribute('src', 'https://example.com/b.png')
})
