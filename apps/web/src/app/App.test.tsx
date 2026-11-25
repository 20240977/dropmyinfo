import { render } from '@testing-library/react'
import { App } from './App'

test('앱 루트가 렌더링된다', () => {
  const { container } = render(<App />)
  expect(container.querySelector('.app')).toBeInTheDocument()
})
