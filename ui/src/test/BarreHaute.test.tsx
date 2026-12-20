// L’onglet affiche Transcrire, comme le titre de l’écran.
// Le contrôle de l’ordre des trois destinations reste identique.
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { SessionContext } from '../lib/sessionContext'
import { BarreHaute } from '../components/BarreHaute'
import { LangProvider } from '../components/LangProvider'
import { ThemeProvider } from '../design/theme'

function monter(props: Partial<React.ComponentProps<typeof BarreHaute>> = {}) {
  const surNaviguer = vi.fn()
  const surRecherche = vi.fn()
  render(
    <LangProvider><ThemeProvider>
      <SessionContext.Provider value={{ utilisateur: { identifiant: 'alice', admin: true }, deconnexion: async () => {} }}>
        <BarreHaute llm={true} diarisation={false} llmEtat="LLM prêt" recherche="" surRecherche={surRecherche} surChangerRecherche={() => {}}
                    vue="library" surNaviguer={surNaviguer} lectureSeule={false} corbeille={0} {...props} />
      </SessionContext.Provider>
    </ThemeProvider></LangProvider>)
  return { surNaviguer, surRecherche }
}

beforeEach(() => { localStorage.clear(); localStorage.setItem('memoglyph.lang', 'fr') })

describe('la barre haute', () => {
  it('contient les trois destinations, le logo, la recherche, les traitements et l’avatar', () => {
    monter({ indicateur: <button type="button">Traitements</button> })
    const barre = screen.getByRole('banner')
    expect(within(barre).getByRole('link', { name: /memoglyph/i })).toBeInTheDocument()
    expect(within(barre).getByRole('search')).toBeInTheDocument()
    const navigation = within(barre).getByRole('navigation')
    expect(within(navigation).getAllByRole('button').map((bouton) => bouton.textContent)).toEqual(['Réunions', 'Transcrire', 'Assistant'])
    expect(within(barre).getByLabelText(/état des services|services status/i)).not.toBeVisible()
    expect(within(barre).getByRole('button', { name: 'Traitements' })).toBeInTheDocument()
    expect(within(barre).getByRole('button', { name: /réglages/i })).toBeInTheDocument()
    // Rien d'autre, visible d'emblée : ni liste de portée, ni langue, ni thème, ni déconnexion (dans Réglages).
    expect(within(barre).queryByRole('combobox', { name: /portée|scope/i })).not.toBeInTheDocument()
    expect(within(barre).queryByRole('button', { name: /partager|share/i })).not.toBeInTheDocument()
  })

  it('le logo est un lien vers Réunions ; le clic simple navigue sans recharger', async () => {
    const { surNaviguer } = monter()
    const logo = screen.getByRole('link', { name: /memoglyph/i })
    expect(logo).toHaveAttribute('href', expect.stringContaining('vue=library'))
    await userEvent.click(logo)
    expect(surNaviguer).toHaveBeenCalledExactlyOnceWith('library')
  })

  it('la recherche rapide envoie la saisie à surRecherche, vide ou non', async () => {
    const { surRecherche } = monter({ recherche: 'budget' })
    await userEvent.click(screen.getByRole('button', { name: /lancer la recherche|run search/i }))
    expect(surRecherche).toHaveBeenCalledWith('budget')
  })

  it('la loupe mobile ouvre Recherche sans saisie', async () => {
    const { surNaviguer, surRecherche } = monter()
    await userEvent.click(screen.getByRole('button', { name: 'Ouvrir la recherche' }))
    expect(surNaviguer).toHaveBeenCalledExactlyOnceWith('search')
    expect(surRecherche).not.toHaveBeenCalled()
  })

  it('la recherche est retirée sur l’écran Recherche, où elle ferait doublon', () => {
    monter({ vue: 'search' })
    expect(screen.queryByRole('search')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Ouvrir la recherche' })).not.toBeInTheDocument()
  })

  it('le menu donne un nom lisible aux indicateurs des services', async () => {
    monter()
    await userEvent.click(screen.getByRole('button', { name: 'Réglages' }))
    const etat = screen.getByLabelText(/état des services|services status/i)
    expect(etat).toBeVisible()
    expect(etat).toHaveTextContent(/modèle|model/i)
    expect(etat).toHaveTextContent('Locuteurs')
    expect(etat.querySelectorAll('.dot.ok').length).toBe(1)
    expect(etat.querySelectorAll('.dot.off').length).toBe(1)
  })
})
