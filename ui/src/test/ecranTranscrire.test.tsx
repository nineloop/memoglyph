/**
 * L'écran Transcrire en deux zones : les réglages du traitement à gauche, le dépôt, « Ranger dans » + « Lancer » puis le suivi à droite.
 * Sur petit écran, les réglages s'ouvrent en fenêtre. Les prérequis des voix sont indiqués près du dépôt.
 *
 * jsdom ne calcule pas la mise en page : on vérifie ici la STRUCTURE (qui est dans quelle zone, dans quel ordre, sur quelle ligne)
 * et le comportement de la fenêtre ; les mesures du bouton viennent de la démo (captures).
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AppConfig } from '../api'
import { annulerTraitement, getReglagesTraitement, streamJob, submitTranscribe } from '../api'
import { LangProvider } from '../components/LangProvider'
import { TranscribePanel } from '../components/TranscribePanel'
import { aucuneFenetreDeConfirmation, avecConfirmation, confirmer as confirmerLaFenetre, fenetreDeConfirmation, refuser } from './confirmation'

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>()
  return { ...actual, submitTranscribe: vi.fn(), streamJob: vi.fn(), getReglagesTraitement: vi.fn(), annulerTraitement: vi.fn() }
})

const CONFIG: AppConfig = {
  engines: ['whisper', 'mistral'], default_engine: 'whisper', default_project: 'Non classé',
  default_project_id: '01KY243SVP5GA31F6KSBYXEAHR', whisper_model: 'w', llm_model: 'l', max_upload_mb: 2048,
  supported_extensions: ['.mp3'], diarization_available: false, llm_available: true,
  llm_providers: ['mistral', 'mlx', 'openai', 'groq'], local_providers: ['mlx'], default_llm_provider: 'mlx',
  llm_ready: { mlx: true, mistral: true, openai: true, groq: false },
  llm_etats: {
    mlx: { lieu: 'local', etat: 'pret' }, mistral: { lieu: 'en_ligne', etat: 'pret' },
    openai: { lieu: 'en_ligne', etat: 'pret' }, groq: { lieu: 'en_ligne', etat: 'non_configure' },
  },
  llm_models: { mlx: 'qwen', mistral: 'mistral-chat', openai: 'gpt-test' },
  sensitivity_levels: ['ultra_confidential', 'confidential', 'standard'], default_sensitivity: 'standard',
} as AppConfig

function monter(options: { fichier?: boolean; langue?: 'fr' | 'en'; traitements?: never; config?: AppConfig } = {}) {
  const { fichier = false, langue = 'fr', traitements, config = CONFIG } = options
  const rendu = render(
    <LangProvider initiale={langue}><TranscribePanel config={config} onCompleted={vi.fn()} traitements={traitements ?? null} /></LangProvider>, { wrapper: avecConfirmation })
  if (fichier) choisir(rendu.container)
  return rendu
}

function choisir(conteneur: HTMLElement, nom = 'visio.mp3') {
  fireEvent.change(conteneur.querySelector('input[type="file"]') as HTMLInputElement,
                   { target: { files: [new File(['audio'], nom, { type: 'audio/mpeg' })] } })
}

const reglages = () => screen.getByRole('region', { name: 'Réglages du traitement' })

beforeEach(() => {
  vi.mocked(submitTranscribe).mockReset().mockResolvedValue('job-1')
  vi.mocked(streamJob).mockReset().mockImplementation(() => vi.fn())
  vi.mocked(getReglagesTraitement).mockReset().mockResolvedValue({ reglages: null })
  vi.mocked(annulerTraitement).mockReset().mockResolvedValue(undefined)
})

describe('deux zones', () => {
  it('les réglages du traitement sont à gauche, avant le dépôt, et déjà là sans fichier choisi', () => {
    monter()
    const panneau = reglages()
    const depot = screen.getByRole('button', { name: /Choisir un fichier/ })
    expect(panneau.compareDocumentPosition(depot) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(within(panneau).getByRole('combobox', { name: 'Langue parlée' })).toBeInTheDocument()
    expect(within(panneau).getByRole('combobox', { name: 'Sensibilité du document' })).toBeInTheDocument()
    expect(within(panneau).queryByRole('checkbox', { name: /Identifier les locuteurs/ })).not.toBeInTheDocument()
  })

  it('le dépôt, « Ranger dans » et le suivi sont hors du panneau des réglages', () => {
    monter({ fichier: true })
    const panneau = reglages()
    expect(panneau).not.toContainElement(screen.getByRole('button', { name: /visio\.mp3/ }))
    expect(panneau).not.toContainElement(screen.getByText('Ranger dans'))
    expect(panneau).not.toContainElement(document.getElementById('process-title'))
  })

  it('« Lancer la transcription » est sur la même ligne que « Ranger dans », et seulement une fois le fichier choisi', () => {
    monter()
    expect(screen.queryByRole('button', { name: 'Lancer la transcription' })).not.toBeInTheDocument()
    choisir(document.body)
    const bouton = screen.getByRole('button', { name: 'Lancer la transcription' })
    const ligne = bouton.closest('[data-ligne="envoi"]') as HTMLElement
    expect(ligne).not.toBeNull()
    expect(within(ligne).getByText('Ranger dans')).toBeInTheDocument()
    expect(reglages()).not.toContainElement(bouton)
  })

  it('le suivi du traitement apparaît sur le même écran dès le lancement', async () => {
    monter({ fichier: true })
    await userEvent.click(screen.getByRole('button', { name: 'Lancer la transcription' }))
    await waitFor(() => expect(streamJob).toHaveBeenCalled())
    expect(screen.getByRole('heading', { name: 'Traitement', level: 2 })).toBeInTheDocument()
    expect(reglages()).not.toContainElement(document.getElementById('process-title'))
  })

  it('à droite, le suivi vient juste après le dépôt, avant la note du compagnon', () => {
    monter({ fichier: true })
    const depot = screen.getByRole('button', { name: /visio\.mp3/ })
    const suivi = document.getElementById('process-title') as HTMLElement
    const compagnon = document.getElementById('companion-title') as HTMLElement
    expect(depot.compareDocumentPosition(suivi) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(suivi.compareDocumentPosition(compagnon) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it.each([
    { langue: 'fr', setup: { installed: false, token_configured: true }, cause: 'Pyannote n’est pas installé.',
      lancer: 'Lancer la transcription' },
    { langue: 'en', setup: { installed: true, token_configured: false }, cause: 'The Hugging Face token is missing.',
      lancer: 'Start the transcription' },
  ] as const)('indique le prérequis manquant avant le dépôt en $langue', async ({ langue, setup, cause, lancer }) => {
    const rendu = monter({ langue, config: { ...CONFIG, diarization_setup: setup } })
    expect(screen.getByText(cause)).toBeInTheDocument()
    expect(screen.getByText(/docs\/installation\.md.*Séparation des voix et signatures vocales/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /docs\/installation\.md/ })).not.toBeInTheDocument()
    choisir(rendu.container)
    await userEvent.click(screen.getByRole('button', { name: lancer }))
    expect(submitTranscribe).toHaveBeenCalledWith(expect.any(File), expect.objectContaining({ diarize: true }))
    expect(screen.queryByText(/Voix à refaire|Voices to redo/)).not.toBeInTheDocument()
  })

  it('« Vous pouvez quitter cette page » est dit tant qu\'un traitement tourne, et pas au repos', async () => {
    monter({ fichier: true })
    expect(screen.queryByText(/Vous pouvez quitter cette page/)).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Lancer la transcription' }))
    await waitFor(() => expect(streamJob).toHaveBeenCalled())
    expect(screen.getByText('Vous pouvez quitter cette page : le traitement continue.')).toBeInTheDocument()
  })

  it('en anglais, la même phrase', async () => {
    monter({ fichier: true, langue: 'en' })
    await userEvent.click(screen.getByRole('button', { name: 'Start the transcription' }))
    await waitFor(() => expect(streamJob).toHaveBeenCalled())
    expect(screen.getByText('You can leave this page: processing continues.')).toBeInTheDocument()
  })

  it('« Annuler » est proposé tant que le traitement attend sa place, et seulement alors', async () => {
    const liste = (enAttente: boolean) => ({
      actifs: 0, en_attente: enAttente ? 1 : 0,
      traitements: [{ id: 'job-1', nature: 'transcription', statut: 'running', en_attente: enAttente, progression: 0,
        titre: 'visio', projet_id: null, projet_nom: '', etape: null, etapes: null, message_code: null,
        message_params: {}, debut: 0, meeting: null, erreur: null, erreur_code: null, erreur_params: {} }],
    })
    const rendu = monter({ fichier: true })
    await userEvent.click(screen.getByRole('button', { name: 'Lancer la transcription' }))
    await waitFor(() => expect(streamJob).toHaveBeenCalled())
    const suivi = () => document.getElementById('process-title')!.closest('aside') as HTMLElement
    expect(within(suivi()).queryByRole('button', { name: 'Annuler' })).not.toBeInTheDocument()

    rendu.rerender(<LangProvider initiale="fr"><TranscribePanel config={CONFIG} onCompleted={vi.fn()} traitements={liste(true) as never} /></LangProvider>)
    const annuler = within(suivi()).getByRole('button', { name: 'Annuler' })
    await userEvent.click(annuler)
    expect(await fenetreDeConfirmation()).toHaveAccessibleName('Annuler ce traitement ?')
    await confirmerLaFenetre(userEvent)
    await waitFor(() => expect(annulerTraitement).toHaveBeenCalledWith('job-1'))

    rendu.rerender(<LangProvider initiale="fr"><TranscribePanel config={CONFIG} onCompleted={vi.fn()} traitements={liste(false) as never} /></LangProvider>)
    expect(within(suivi()).queryByRole('button', { name: 'Annuler' })).not.toBeInTheDocument()
  })

  it('refuser la confirmation n’annule rien', async () => {
    const liste = {
      actifs: 0, en_attente: 1,
      traitements: [{ id: 'job-1', nature: 'transcription', statut: 'running', en_attente: true, progression: 0,
        titre: 'visio', projet_id: null, projet_nom: '', etape: null, etapes: null, message_code: null,
        message_params: {}, debut: 0, meeting: null, erreur: null, erreur_code: null, erreur_params: {} }],
    }
    const rendu = monter({ fichier: true })
    await userEvent.click(screen.getByRole('button', { name: 'Lancer la transcription' }))
    await waitFor(() => expect(streamJob).toHaveBeenCalled())
    rendu.rerender(<LangProvider initiale="fr"><TranscribePanel config={CONFIG} onCompleted={vi.fn()} traitements={liste as never} /></LangProvider>)
    await userEvent.click(screen.getByRole('button', { name: 'Annuler' }))
    await refuser(userEvent)
    aucuneFenetreDeConfirmation()
    expect(annulerTraitement).not.toHaveBeenCalled()
  })
})

describe('sur petit écran, les réglages s’ouvrent en fenêtre', () => {
  it('le bouton d’ouverture annonce l’état, la fenêtre n’est modale que tant qu’elle est ouverte', async () => {
    monter({ fichier: true })
    const ouvrir = screen.getByRole('button', { name: 'Réglages du traitement' })
    expect(ouvrir).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()               // fermée : une région ordinaire, pas un dialogue modal
    expect(reglages()).not.toHaveAttribute('aria-modal')                       // et rien ne le laisse entendre
    await userEvent.click(ouvrir)
    const fenetre = screen.getByRole('dialog', { name: 'Réglages du traitement' })
    expect(fenetre).toHaveAttribute('aria-modal', 'true')
    expect(ouvrir).toHaveAttribute('aria-expanded', 'true')
  })

  it('le focus entre dans la fenêtre, Échap la ferme, le focus revient au bouton qui l’a ouverte', async () => {
    monter({ fichier: true })
    const ouvrir = screen.getByRole('button', { name: 'Réglages du traitement' })
    await userEvent.click(ouvrir)
    const fenetre = screen.getByRole('dialog')
    await waitFor(() => expect(fenetre).toContainElement(document.activeElement as HTMLElement))
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(ouvrir).toHaveFocus()
    expect(ouvrir).toHaveAttribute('aria-expanded', 'false')
  })

  it('un bouton « Fermer » ferme aussi la fenêtre et rend le focus', async () => {
    monter({ fichier: true })
    const ouvrir = screen.getByRole('button', { name: 'Réglages du traitement' })
    await userEvent.click(ouvrir)
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Fermer les réglages' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(ouvrir).toHaveFocus()
  })

  it('Tab reste dans la fenêtre ouverte (le focus boucle)', async () => {
    monter({ fichier: true })
    await userEvent.click(screen.getByRole('button', { name: 'Réglages du traitement' }))
    const fenetre = screen.getByRole('dialog')
    for (let i = 0; i < 40; i++) {
      await userEvent.tab()
      expect(fenetre).toContainElement(document.activeElement as HTMLElement)
    }
  })

  it('les choix faits dans la fenêtre sont ceux de l’envoi, et la fenêtre fermée ne les perd pas', async () => {
    monter({ fichier: true })
    await userEvent.click(screen.getByRole('button', { name: 'Réglages du traitement' }))
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Langue parlée' }), 'es')
    await userEvent.keyboard('{Escape}')
    await userEvent.click(screen.getByRole('button', { name: 'Lancer la transcription' }))
    await waitFor(() => expect(submitTranscribe).toHaveBeenCalled())
    expect(vi.mocked(submitTranscribe).mock.calls[0][1]).toMatchObject({ language: 'es' })
  })

  it('en anglais, mêmes noms : « Processing settings », « Close the settings »', async () => {
    monter({ fichier: true, langue: 'en' })
    const ouvrir = screen.getByRole('button', { name: 'Processing settings' })
    await userEvent.click(ouvrir)
    const fenetre = screen.getByRole('dialog', { name: 'Processing settings' })
    expect(within(fenetre).getByRole('button', { name: 'Close the settings' })).toBeInTheDocument()
  })
})
