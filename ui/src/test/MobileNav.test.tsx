import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { LangProvider } from '../components/LangProvider'
import { MenuReglages } from '../components/MenuReglages'
import { ThemeProvider } from '../design/theme'

function monter(vue = 'library', surNaviguer = vi.fn()) {
  render(<LangProvider><ThemeProvider>
    <MenuReglages vue={vue} surNaviguer={surNaviguer} lectureSeule={false} corbeille={3} etatServices={null} />
  </ThemeProvider></LangProvider>)
  return { surNaviguer, avatar: screen.getByRole('button', { name: 'Réglages' }) }
}

beforeEach(() => { localStorage.clear(); localStorage.setItem('memoglyph.lang', 'fr') })

describe('les écrans secondaires dans le menu de l’avatar', () => {
  it('reste fermé tant qu’on ne le touche pas ; un toucher ouvre les autres écrans', async () => {
    const { avatar } = monter()
    expect(avatar).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('button', { name: 'Voix' })).not.toBeInTheDocument()
    await userEvent.click(avatar)
    expect(avatar).toHaveAttribute('aria-expanded', 'true')
    const menu = within(screen.getByRole('group', { name: 'Réglages' }))
    for (const nom of ['Voix', 'Usage', /^Entretien/]) {
      expect(menu.getByRole('button', { name: nom })).toBeInTheDocument()
    }
  })

  it('chaque écran secondaire est à deux touches et le menu se referme', async () => {
    const { surNaviguer, avatar } = monter()
    await userEvent.click(avatar)
    await userEvent.click(screen.getByRole('button', { name: /^Entretien/ }))
    expect(surNaviguer).toHaveBeenCalledWith('maintenance')
    expect(avatar).toHaveAttribute('aria-expanded', 'false')
  })

  it('Échap referme et rend le focus à l’avatar ; un toucher à côté referme aussi', async () => {
    const { avatar } = monter()
    await userEvent.click(avatar)
    await userEvent.keyboard('{Escape}')
    expect(avatar).toHaveAttribute('aria-expanded', 'false')
    expect(avatar).toHaveFocus()
    await userEvent.click(avatar)
    await userEvent.click(document.body)
    expect(avatar).toHaveAttribute('aria-expanded', 'false')
  })

  it('marque l’écran courant dans le menu', async () => {
    const { avatar } = monter('voices')
    await userEvent.click(avatar)
    expect(screen.getByRole('button', { name: 'Voix' })).toHaveAttribute('aria-current', 'page')
  })

  it('montre le compte de la corbeille uniquement dans Entretien', async () => {
    const { avatar } = monter()
    expect(within(avatar).queryByText('3')).not.toBeInTheDocument()
    await userEvent.click(avatar)
    expect(within(screen.getByRole('button', { name: /^Entretien/ })).getByText('3')).toBeInTheDocument()
  })
})
