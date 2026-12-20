import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { RegenererCompteRendu } from '../components/RegenererCompteRendu'
import { modelesPrets } from '../lib/modelesPrets'
import { LangProvider } from '../components/LangProvider'
import { TraitementsContext } from '../lib/traitementsContext'
import { getCloudUltra, getConfig, getReglagesTraitement, lancerCompteRendu, setReglagesTraitement, type ListeTraitements, type Traitement } from '../api'
import { CATALOGUES } from '../lib/messages'
import { aucuneFenetreDeConfirmation, avecConfirmation, confirmer as confirmerLaFenetre, fenetreDeConfirmation, phraseDeLaFenetre, refuser } from './confirmation'

vi.mock('../api', async () => {
  const actual = await vi.importActual<typeof import('../api')>('../api')
  return { ...actual, getConfig: vi.fn(), lancerCompteRendu: vi.fn(), getCloudUltra: vi.fn(), getReglagesTraitement: vi.fn(), setReglagesTraitement: vi.fn() }
})

const RETENU = (fournisseur: string) => ({
  reglages: { fournisseur, langue: '', resultats: { compte_rendu: true, titre_resume: true, locuteurs: false } },
})

const CONFIG = {
  llm_providers: ['mistral', 'mlx', 'openai', 'anthropic', 'compatible'],
  local_providers: ['mlx'],
  default_llm_provider: 'mlx',
  llm_ready: { mlx: true, mistral: true, openai: false, anthropic: true, compatible: false },
  llm_models: { mlx: 'Qwen3-8B', mistral: 'mistral-small-latest', openai: 'gpt-x', anthropic: 'claude-sonnet-5-5', compatible: '' },
}

function traitement(sur: Partial<Traitement>): Traitement {
  return { id: 'j1', nature: 'compte-rendu', statut: 'running', en_attente: false, progression: 0.3, titre: 'Point prix',
    projet_id: 'P1', projet_nom: 'Équipe', etape: 1, etapes: 3, message_code: 'step.report.extract', message_params: {},
    debut: 0, meeting: null, erreur: null, erreur_code: null, erreur_params: {}, ...sur }
}

function monter(options: { liste?: ListeTraitements | null; rafraichir?: () => void; suivre?: () => void
  surTermine?: (n: string) => void; langue?: 'fr' | 'en'; ultra?: boolean; redaction?: boolean; refusHistorique?: boolean } = {}) {
  const rafraichir = options.rafraichir ?? vi.fn()
  const suivre = options.suivre ?? vi.fn()
  const rendu = (liste: ListeTraitements | null) => (
    <LangProvider initiale={options.langue ?? 'fr'}>
      <TraitementsContext.Provider value={{ liste, rafraichir, suivre }}>
        <RegenererCompteRendu name="reunion.md" documentScope="all" surTermine={options.surTermine}
                              ultra={options.ultra} redaction={options.redaction}
                              contexteCompteRenduDepasse={options.refusHistorique} />
      </TraitementsContext.Provider>
    </LangProvider>
  )
  const vue = render(rendu(options.liste ?? null), { wrapper: avecConfirmation })
  return { ...vue, rafraichir, suivre, avec: (liste: ListeTraitements | null) => vue.rerender(rendu(liste)) }
}

beforeEach(() => {
  vi.mocked(getConfig).mockReset().mockResolvedValue(CONFIG as never)
  vi.mocked(lancerCompteRendu).mockReset().mockResolvedValue({ job_id: 'j1' })
  vi.mocked(getCloudUltra).mockReset().mockResolvedValue({ autorise: false } as never)
  vi.mocked(getReglagesTraitement).mockReset().mockResolvedValue({ reglages: null })
  vi.mocked(setReglagesTraitement).mockReset()
})

describe('modelesPrets', () => {
  it('liste exactement les fournisseurs proposés ET prêts, le modèle local d’abord', () => {
    expect(modelesPrets(CONFIG)).toEqual(['mlx', 'mistral', 'anthropic'])
  })
  it('un fournisseur prêt mais non proposé n’y figure jamais, ni l’alias « cloud »', () => {
    const config = { ...CONFIG, llm_providers: ['mlx', 'cloud'], llm_ready: { ...CONFIG.llm_ready, cloud: true, openai: true } }
    expect(modelesPrets(config)).toEqual(['mlx'])
  })
  it('sans aucune disponibilité déclarée : rien', () => {
    expect(modelesPrets({ llm_providers: ['mlx'], local_providers: ['mlx'] })).toEqual([])
  })
})

describe('RegenererCompteRendu', () => {
  it('montre les lieux et les services prêts ; un fournisseur non configuré est grisé, sans bouton', async () => {
    monter()
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    const choix = await screen.findAllByRole('radio')
    expect(choix.map((r) => (r as HTMLInputElement).value)).toEqual(['mlx', 'mistral', 'anthropic'])
    expect(screen.getByRole('heading', { name: 'Régénérer le compte rendu' })).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'En local' })).toHaveAccessibleDescription('Rien ne part en ligne.')
    expect(screen.queryByText(/Qwen3-8B|mistral-small-latest|claude-sonnet-5-5/)).not.toBeInTheDocument()
    // Les fournisseurs non configurés se montrent, en grisé, avec une aide d'une ligne (jamais un bouton à choisir).
    for (const nom of ['OpenAI', 'Serveur compatible OpenAI']) {
      const ligne = screen.getByText(nom).closest('li') as HTMLElement
      expect(ligne).toHaveAttribute('aria-disabled', 'true')
      expect(ligne).toHaveTextContent('Non configuré')
    }
    // Les choix sont de vrais boutons radio dans un groupe nommé.
    expect(screen.getByRole('group', { name: 'Où le rédiger' })).toBeTruthy()
  })

  it('sans fournisseur en ligne prêt : le seul modèle local, avec la marche à suivre', async () => {
    vi.mocked(getConfig).mockResolvedValue({ ...CONFIG, llm_ready: { mlx: true } } as never)
    monter()
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    expect(await screen.findAllByRole('radio')).toHaveLength(1)
    expect(screen.getByText(/Seul le modèle local est proposé/)).toBeTruthy()
    // Pas de lien externe : `tests/unit/test_aucune_telemetrie.py` interdit toute URL absolue dans l'interface.
    expect(screen.getByText(/Ajouter un fournisseur : voir la page Local et en ligne de la documentation/)).toBeTruthy()
    expect(screen.queryByRole('link', { name: /fournisseur/ })).toBeNull()
  })

  it('aucun modèle prêt : une phrase, pas de bouton de lancement', async () => {
    vi.mocked(getConfig).mockResolvedValue({ ...CONFIG, llm_ready: {} } as never)
    monter()
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    expect(await screen.findByText('Aucun modèle n’est prêt pour l’instant.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Régénérer ce compte rendu' })).toBeNull()
  })

  it('le lancement apparaît dans l’indicateur : la liste est rafraîchie tout de suite, avec « Suivre »', async () => {
    const { rafraichir, suivre } = monter()
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    await screen.findAllByRole('radio')
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer ce compte rendu' }))
    expect(lancerCompteRendu).toHaveBeenCalledWith('reunion.md', 'all', 'mlx')
    expect(rafraichir).toHaveBeenCalledTimes(1)
    expect(await screen.findByText(/En local. Vous pouvez quitter cette page./)).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: 'Suivre' }))
    expect(suivre).toHaveBeenCalledTimes(1)
  })

  it('un fournisseur en ligne demande une confirmation avant que le texte parte', async () => {
    monter()
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    await userEvent.click(await screen.findByRole('radio', { name: /Mistral/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer ce compte rendu' }))
    expect(await phraseDeLaFenetre()).toContain('Mistral')
    expect(within(await fenetreDeConfirmation()).getByRole('button', { name: 'Envoyer le transcript' })).toBeInTheDocument()
    await refuser(userEvent)
    expect(lancerCompteRendu).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer ce compte rendu' }))
    await confirmerLaFenetre(userEvent)
    expect(lancerCompteRendu).toHaveBeenCalledWith('reunion.md', 'all', 'mistral')
  })

  it('une réunion ultra-confidentielle montre une raison unique sous En ligne, même replié', async () => {
    monter({ ultra: true })
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    const radios = await screen.findAllByRole('radio') as HTMLInputElement[]
    const parValeur = Object.fromEntries(radios.map((r) => [r.value, r]))
    expect(parValeur.mlx.disabled).toBe(false)
    expect(parValeur.mistral.disabled).toBe(true)
    expect(parValeur.anthropic.disabled).toBe(true)
    const bouton = screen.getByRole('button', { name: 'En ligne' })
    const raison = screen.getByText('En local seulement, sauf accord du propriétaire.', { exact: true })
    expect(bouton.nextElementSibling).toBe(raison)
    expect(raison).toBeVisible()
    expect(screen.getByRole('group')).toHaveAttribute('aria-describedby', raison.id)
    for (const p of ['mistral', 'anthropic']) {
      expect(parValeur[p]).toHaveAccessibleDescription(raison.textContent!)
    }
    expect(parValeur.mlx).toHaveAccessibleDescription('Rien ne part en ligne.')
    expect(screen.queryByText(/Non autorisé|Local uniquement/)).not.toBeInTheDocument()
    await userEvent.click(bouton)
    expect(bouton).toHaveAttribute('aria-expanded', 'false')
    expect(raison).toBeVisible()
  })

  it('en ultra, le local est présélectionné même si le fournisseur retenu par le compte est en ligne, et rien ne demande de confirmation', async () => {
    vi.mocked(getReglagesTraitement).mockResolvedValue(RETENU('anthropic'))
    monter({ ultra: true })
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    expect(((await screen.findByRole('radio', { name: /^(En local|Local)$/ })) as HTMLInputElement).checked).toBe(true)
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer ce compte rendu' }))
    aucuneFenetreDeConfirmation()
    expect(lancerCompteRendu).toHaveBeenCalledWith('reunion.md', 'all', 'mlx')
  })

  it('si le compte autorise le cloud pour son ultra-confidentiel, les fournisseurs en ligne redeviennent choisissables', async () => {
    vi.mocked(getCloudUltra).mockResolvedValue({ autorise: true } as never)
    monter({ ultra: true })
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    await screen.findAllByRole('radio')
    await waitFor(() => expect((screen.getByRole('radio', { name: /Mistral/ }) as HTMLInputElement).disabled).toBe(false))
    expect(screen.queryByText(/En local seulement, sauf accord du propriétaire/)).not.toBeInTheDocument()
  })

  it('hors ultra, aucune option n\'est désactivée', async () => {
    monter()
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    const radios = await screen.findAllByRole('radio') as HTMLInputElement[]
    expect(radios.every((r) => !r.disabled)).toBe(true)
    expect(screen.queryByText(/Non autorisé/)).toBeNull()
  })

  it('au clavier : Échap referme le panneau et rend le focus au bouton', async () => {
    monter()
    const bouton = screen.getByRole('button', { name: 'Régénérer' })
    bouton.focus()
    await userEvent.keyboard('{Enter}')
    const radio = (await screen.findAllByRole('radio'))[0]
    radio.focus()
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('group', { name: 'Où le rédiger' })).toBeNull()
    expect(bouton).toHaveFocus()
    expect(bouton).toHaveAttribute('aria-expanded', 'false')
  })

  it('le choix vaut pour cette régénération seulement : les réglages du compte ne sont jamais écrits', async () => {
    monter()
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    await userEvent.click(await screen.findByRole('radio', { name: /Mistral/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer ce compte rendu' }))
    await confirmerLaFenetre(userEvent)
    expect(lancerCompteRendu).toHaveBeenCalledWith('reunion.md', 'all', 'mistral')
    expect(setReglagesTraitement).not.toHaveBeenCalled()      // les prochains envois, le CR à la demande et l'Assistant restent où le compte les a mis
  })

  it('présélectionne le fournisseur retenu par le compte s’il est prêt', async () => {
    vi.mocked(getReglagesTraitement).mockResolvedValue(RETENU('anthropic'))
    monter()
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    expect((await screen.findByRole('radio', { name: /Anthropic/ }) as HTMLInputElement).checked).toBe(true)
  })

  it('retombe sur « Local » quand le fournisseur retenu n’est plus prêt (clé retirée) ou n’existe plus', async () => {
    for (const retenu of ['openai', 'disparu']) {
      vi.mocked(getReglagesTraitement).mockResolvedValue(RETENU(retenu))
      const { unmount } = monter()
      await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
      expect((await screen.findByRole('radio', { name: /^(En local|Local)$/ }) as HTMLInputElement).checked).toBe(true)
      unmount()
    }
  })

  it('dans Rédiger, indique le fournisseur indisponible jusqu’au choix d’un autre', async () => {
    vi.mocked(getReglagesTraitement).mockResolvedValue(RETENU('openai'))
    monter({ redaction: true })
    await userEvent.click(screen.getByRole('button', { name: 'Rédiger le compte rendu' }))
    const avertissement = await screen.findByText(/OpenAI, retenu pour votre compte, n’est pas configuré/)
    expect(await screen.findByRole('radio', { name: /^(En local|Local)$/ })).toBeChecked()
    await userEvent.click(screen.getByRole('radio', { name: /Mistral/ }))
    expect(avertissement).not.toBeInTheDocument()
    expect(setReglagesTraitement).not.toHaveBeenCalled()
  })

  it('le refus de la règle d’envoi s’affiche en une phrase, sans le texte brut du serveur', async () => {
    vi.mocked(lancerCompteRendu).mockRejectedValue(
      new Error('HTTP 403: {"detail":"Un document ultra-confidentiel ne part pas vers un fournisseur cloud"}'))
    monter()
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    await userEvent.click(await screen.findByRole('radio', { name: /Anthropic/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer ce compte rendu' }))
    await confirmerLaFenetre(userEvent)
    const alerte = await screen.findByRole('alert')
    expect(alerte.textContent).toBe('Cette réunion est ultra-confidentielle : elle ne part vers aucun fournisseur en ligne. Choisir le modèle local.')
    expect(alerte.textContent).not.toMatch(/HTTP|detail/)
  })

  it('une panne sans code connu dit la phrase du contexte : ni « HTTP », ni le texte de l’exception', async () => {
    vi.mocked(lancerCompteRendu).mockRejectedValue(new Error('HTTP 500: {"detail":"regeneration-brute"}'))
    monter()
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    await screen.findAllByRole('radio')
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer ce compte rendu' }))

    expect((await screen.findByRole('alert')).textContent).toBe('La régénération n’a pas pu démarrer.')
    expect(document.body.textContent).not.toMatch(/HTTP|regeneration-brute/)
  })

  it('trop de travail : une phrase claire', async () => {
    vi.mocked(lancerCompteRendu).mockRejectedValue(new Error('HTTP 429: {"detail":"1 traitement(s) déjà en cours"}'))
    monter()
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    await screen.findAllByRole('radio')
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer ce compte rendu' }))
    expect((await screen.findByRole('alert')).textContent).toBe('Un autre traitement est en cours : réessayer à sa fin.')
  })

  it('le bouton est bloqué tant que le traitement tourne, puis la nouvelle version est annoncée', async () => {
    const surTermine = vi.fn()
    const vue = monter({ surTermine })
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    await screen.findAllByRole('radio')
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer ce compte rendu' }))
    vue.avec({ traitements: [traitement({})], actifs: 1, en_attente: 0 })
    await waitFor(() => expect((screen.getByRole('button', { name: 'Régénérer ce compte rendu' }) as HTMLButtonElement).disabled).toBe(true))
    vue.avec({ traitements: [traitement({ statut: 'done', meeting: { name: 'reunion — CR (2).md' } })], actifs: 0, en_attente: 0 })
    await waitFor(() => expect(surTermine).toHaveBeenCalledWith('reunion — CR (2).md'))
    expect(await screen.findByText('Nouvelle version prête.')).toBeTruthy()
  })

  it('un traitement en échec le dit et renvoie à la vue des traitements', async () => {
    const vue = monter()
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    await screen.findAllByRole('radio')
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer ce compte rendu' }))
    vue.avec({ traitements: [traitement({ statut: 'error', erreur: 'boom' })], actifs: 0, en_attente: 0 })
    expect((await screen.findByRole('alert')).textContent).toBe('La rédaction n’a pas abouti. Vous pouvez relancer.')
  })

  it('un refus de contexte efface le choix et exige une confirmation avant l’envoi en ligne', async () => {
    const vue = monter({ redaction: true })
    await userEvent.click(screen.getByRole('button', { name: /Rédiger le compte rendu/ }))
    await screen.findAllByRole('radio')
    const bouton = screen.getByRole('button', { name: 'Rédiger ce compte rendu' })
    await userEvent.click(bouton)
    vue.avec({ traitements: [traitement({
      statut: 'error', erreur: 'diagnostic interne', erreur_code: 'step.error.contextExceeded',
    })], actifs: 0, en_attente: 0 })

    const alerte = await screen.findByRole('alert')
    expect(alerte).toHaveTextContent('Réunion trop longue pour être rédigée en local.')
    expect(alerte).toHaveTextContent('Vous pouvez la rédiger en ligne.')
    expect(alerte).not.toHaveTextContent('diagnostic interne')
    const local = screen.getByRole('radio', { name: /^(En local|Local)$/ })
    expect(local).toBeDisabled()
    expect(screen.queryAllByRole('radio', { checked: true })).toHaveLength(0)
    expect(bouton).toBeDisabled()
    await userEvent.click(local)
    await userEvent.click(bouton)
    expect(lancerCompteRendu).toHaveBeenCalledOnce()

    await userEvent.click(screen.getByRole('radio', { name: /Mistral/ }))
    expect(bouton).toBeEnabled()
    await userEvent.click(bouton)
    expect(await phraseDeLaFenetre()).toContain('Mistral')
    await refuser(userEvent)
    expect(lancerCompteRendu).toHaveBeenCalledOnce()

    await userEvent.click(bouton)
    await confirmerLaFenetre(userEvent)
    expect(lancerCompteRendu).toHaveBeenCalledTimes(2)
    expect(lancerCompteRendu).toHaveBeenLastCalledWith('reunion.md', 'all', 'mistral')
  })

  it.each([
    { ultra: false, enLigne: true, aide: 'Vous pouvez la rédiger en ligne.' },
    { ultra: false, enLigne: false, aide: 'Pour la rédiger, réglez un service en ligne dans Réglages, Services.' },
    { ultra: true, enLigne: true, aide: 'Elle ne peut pas partir en ligne sans l’accord du propriétaire.' },
  ])('rouvre un refus de contexte avec une seule aide ($aide)', async ({ ultra, enLigne, aide }) => {
    if (!enLigne) vi.mocked(getConfig).mockResolvedValue({ ...CONFIG, llm_ready: { mlx: true } } as never)
    vi.mocked(getReglagesTraitement).mockResolvedValue(RETENU('mistral'))
    monter({ refusHistorique: true, ultra, redaction: true })
    await userEvent.click(screen.getByRole('button', { name: 'Rédiger le compte rendu' }))

    const alerte = await screen.findByRole('alert')
    expect(await within(alerte).findByText(aide)).toBeInTheDocument()
    expect(within(alerte).getAllByRole('paragraph')).toHaveLength(2)
    const local = screen.getByRole('radio', { name: /^(En local|Local)$/ })
    expect(local).toBeDisabled()
    expect(local).toHaveAttribute('aria-describedby', alerte.id)
    expect(screen.queryAllByRole('radio', { checked: true })).toHaveLength(0)
    const bouton = screen.getByRole('button', { name: 'Rédiger ce compte rendu' })
    expect(bouton).toBeDisabled()
    if (enLigne) {
      const mistral = screen.getByRole('radio', { name: /Mistral/ })
      if (ultra) {
        expect(mistral).toBeDisabled()
        expect(mistral).toHaveAttribute('aria-describedby', alerte.id)
        expect(screen.queryByText(/En local seulement|Local uniquement|Non autorisé/)).not.toBeInTheDocument()
      }
      else expect(mistral).toBeEnabled()
    } else {
      expect(screen.queryByRole('radio', { name: /Mistral/ })).toBeNull()
    }
    await userEvent.click(bouton)
    expect(lancerCompteRendu).not.toHaveBeenCalled()
  })

  it('après un échec de régénération, « Suivre » reste affiché à côté du message et ouvre la vue des traitements', async () => {
    const suivre = vi.fn()
    const vue = monter({ suivre })
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    await screen.findAllByRole('radio')
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer ce compte rendu' }))
    vue.avec({ traitements: [traitement({ statut: 'error', erreur: 'boom' })], actifs: 0, en_attente: 0 })
    await screen.findByRole('alert')

    await userEvent.click(screen.getByRole('button', { name: 'Suivre' }))
    expect(suivre).toHaveBeenCalledTimes(1)
    // Le bouton n'est pas dans la zone annoncée : « Suivre » n'est pas lu comme faisant partie du message d'échec.
    expect(screen.getByRole('alert')).not.toContainElement(screen.getByRole('button', { name: 'Suivre' }))
  })

  it('le lancement suivant remet l’échec à zéro : un refus de départ n’affiche pas « Suivre »', async () => {
    const vue = monter()
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer' }))
    await screen.findAllByRole('radio')
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer ce compte rendu' }))
    vue.avec({ traitements: [traitement({ statut: 'error', erreur: 'boom' })], actifs: 0, en_attente: 0 })
    await screen.findByRole('button', { name: 'Suivre' })

    vi.mocked(lancerCompteRendu).mockRejectedValue(new Error('HTTP 429: {"detail":"1 traitement(s) déjà en cours"}'))
    await userEvent.click(screen.getByRole('button', { name: 'Régénérer ce compte rendu' }))

    expect((await screen.findByRole('alert')).textContent).toBe('Un autre traitement est en cours : réessayer à sa fin.')
    expect(screen.queryByRole('button', { name: 'Suivre' })).toBeNull()
  })

  it('en anglais, le bouton de suivi après un échec est « Follow »', async () => {
    const vue = monter({ langue: 'en' })
    await userEvent.click(screen.getByRole('button', { name: 'Regenerate' }))
    await screen.findAllByRole('radio')
    await userEvent.click(screen.getByRole('button', { name: 'Regenerate this report' }))
    vue.avec({ traitements: [traitement({ statut: 'error', erreur: 'boom' })], actifs: 0, en_attente: 0 })
    expect((await screen.findByRole('alert')).textContent).toBe('The report couldn’t be written. You can try again.')
    expect(screen.getByRole('button', { name: 'Follow' })).toBeTruthy()
  })

  it('aucun message de l’interface n’invite à une action qui n’existe plus (lancer Ollama, renseigner une clé dans Maintenance)', () => {
    const impasses = [/lanc\w+ Ollama/i, /run Ollama/i, /cl[ée][^.]*Maintenance/i, /Maintenance[^.]*cl[ée]/i, /key[^.]*Maintenance/i, /Maintenance[^.]*key/i]
    const fautes: string[] = []
    for (const langue of ['fr', 'en'] as const) {
      for (const [cle, valeur] of Object.entries(CATALOGUES[langue])) {
        if (impasses.some((re) => re.test(valeur))) fautes.push(`${langue} ${cle}`)
      }
    }
    expect(fautes).toEqual([])
  })

  it('tout existe en anglais', async () => {
    monter({ langue: 'en' })
    await userEvent.click(screen.getByRole('button', { name: 'Regenerate' }))
    expect(await screen.findByRole('group', { name: 'Where to write it' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Regenerate this report' })).toBeTruthy()
    expect(screen.getByRole('radio', { name: /^(En local|Local)$/ })).toBeTruthy()
  })

  it('les libellés ont les mêmes clés en français et en anglais, sans répétition de texte français', () => {
    const cles = Object.keys(CATALOGUES.fr).filter((c) => c.startsWith('regenerer.'))
    expect(cles.length).toBeGreaterThanOrEqual(15)
    for (const cle of cles) {
      const fr = (CATALOGUES.fr as Record<string, string>)[cle]
      const en = (CATALOGUES.en as Record<string, string>)[cle]
      expect(en, cle).toBeTruthy()
      expect(en, cle).not.toBe(fr)
      expect(en.match(/\{[a-z]+\}/g)?.sort(), cle).toEqual(fr.match(/\{[a-z]+\}/g)?.sort())
    }
  })
})
