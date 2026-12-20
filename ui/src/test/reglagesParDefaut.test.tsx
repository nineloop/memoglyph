/** Réglages de transcription du compte. */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AppConfig, ReglagesTraitement } from '../api'
import { getReglagesTraitement, retenirReglagesTranscription, streamJob, submitTranscribe } from '../api'
import { LangProvider } from '../components/LangProvider'
import { TranscribePanel } from '../components/TranscribePanel'

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>()
  return {
    ...actual, submitTranscribe: vi.fn(), streamJob: vi.fn(), getReglagesTraitement: vi.fn(), retenirReglagesTranscription: vi.fn(),
  }
})

const CONFIG: AppConfig = {
  engines: ['whisper', 'mistral'], default_engine: 'whisper', default_project: 'Non classé',
  default_project_id: '01KY243SVP5GA31F6KSBYXEAHR', whisper_model: 'w', llm_model: 'l', max_upload_mb: 2048,
  supported_extensions: ['.mp3'], diarization_available: true, llm_available: true,
  llm_providers: ['mistral', 'mlx', 'openai'], local_providers: ['mlx'], default_llm_provider: 'mlx',
  llm_ready: { mlx: true, mistral: true, openai: true },
  llm_models: { mlx: 'qwen3-4b-mlx', mistral: 'mistral-chat-test', openai: 'gpt-test' },
  sensitivity_levels: ['ultra_confidential', 'confidential', 'standard'], default_sensitivity: 'standard',
} as AppConfig

const retenus = (sur: Partial<ReglagesTraitement> = {}) => ({
  reglages: { fournisseur: 'openai', langue: '', resultats: { compte_rendu: true, titre_resume: true, locuteurs: false }, ...sur },
})

function monter(config: AppConfig = CONFIG) {
  const rendu = render(<LangProvider initiale="fr"><TranscribePanel config={config} onCompleted={vi.fn()} /></LangProvider>)
  const input = rendu.container.querySelector('input[type="file"]') as HTMLInputElement
  fireEvent.change(input, { target: { files: [new File(['audio'], 'visio.mp3', { type: 'audio/mpeg' })] } })
  return rendu
}

const lancer = () => userEvent.click(screen.getByRole('button', { name: 'Lancer la transcription' }))
const envoi = () => vi.mocked(submitTranscribe).mock.calls[0][1]

beforeEach(() => {
  localStorage.clear()
  vi.mocked(submitTranscribe).mockReset().mockResolvedValue('job-1')
  vi.mocked(streamJob).mockReset().mockImplementation(() => vi.fn())
  vi.mocked(getReglagesTraitement).mockReset().mockResolvedValue({ reglages: null })
  vi.mocked(retenirReglagesTranscription).mockReset().mockResolvedValue(undefined)
})

describe('à l\'ouverture', () => {
  it('lire les réglages et faire un choix dans le formulaire n’écrit pas au compte', async () => {
    vi.mocked(getReglagesTraitement).mockResolvedValue(retenus({ langue: 'fr' }))
    monter()
    const langue = screen.getByRole('combobox', { name: 'Langue parlée' })
    await waitFor(() => expect(langue).toHaveValue('fr'))
    await userEvent.selectOptions(langue, 'es')
    expect(langue).toHaveValue('es')
    expect(retenirReglagesTranscription).not.toHaveBeenCalled()
  })

  it('des réglages illisibles (serveur muet) : les valeurs de départ, l\'écran reste utilisable', async () => {
    vi.mocked(getReglagesTraitement).mockRejectedValue(new Error('hors ligne'))
    monter()
    await lancer()
    await waitFor(() => expect(submitTranscribe).toHaveBeenCalled())
    expect(envoi()).toMatchObject({ audioSurCeMac: true })
  })

  it('la langue choisie avant la lecture des réglages est conservée', async () => {
    let arrivee: (valeur: { reglages: ReglagesTraitement | null }) => void = () => {}
    vi.mocked(getReglagesTraitement).mockReturnValue(new Promise((resolve) => { arrivee = resolve }))
    monter()
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Langue parlée' }), 'es')

    await act(async () => arrivee(retenus({
      langue: 'fr', resultats: { compte_rendu: true, titre_resume: true, locuteurs: true },
    })))
    await lancer()
    expect(envoi()).toMatchObject({ audioSurCeMac: true, language: 'es', diarize: true })
  })

  it('un document ultra-confidentiel choisi avant l\'arrivée des réglages reste local : le fournisseur en ligne retenu ne s\'applique pas', async () => {
    let arrivee: (valeur: { reglages: ReglagesTraitement | null }) => void = () => {}
    vi.mocked(getReglagesTraitement).mockReturnValue(new Promise((resolve) => { arrivee = resolve }))
    monter()
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Sensibilité du document' }), 'ultra_confidential')

    arrivee(retenus({ fournisseur: 'openai' }))
    await new Promise((fin) => setTimeout(fin, 0))
    await lancer()
    await waitFor(() => expect(submitTranscribe).toHaveBeenCalled())
    expect(envoi()).toMatchObject({ audioSurCeMac: true, sensitivity: 'ultra_confidential' })
    expect(envoi()).not.toHaveProperty('llm_provider')
  })

  it('applique la langue et demande les voix malgré le choix « sans locuteurs » enregistré', async () => {
    vi.mocked(getReglagesTraitement).mockResolvedValue(retenus({
      fournisseur: 'mlx', langue: 'es', resultats: { compte_rendu: false, titre_resume: false, locuteurs: false } }))
    monter()

    await waitFor(() => expect(screen.getByRole('combobox', { name: 'Langue parlée' })).toHaveValue('es'))
    expect(screen.queryByRole('checkbox', { name: /Identifier les locuteurs/ })).not.toBeInTheDocument()
    await lancer()
    await waitFor(() => expect(submitTranscribe).toHaveBeenCalled())
    expect(envoi()).toMatchObject({ language: 'es', diarize: true })
  })

  it('une langue retenue hors de la liste rouvre « Autre » avec ce code', async () => {
    vi.mocked(getReglagesTraitement).mockResolvedValue(retenus({ fournisseur: 'mlx', langue: 'pt' }))
    monter()
    await waitFor(() => expect(screen.getByRole('combobox', { name: 'Langue parlée' })).toHaveValue('__other__'))
    expect(screen.getByRole('textbox', { name: 'Code langue Whisper' })).toHaveValue('pt')
  })
})

describe('« Retenir comme réglages par défaut »', () => {
  const retenir = () => userEvent.click(screen.getByRole('button', { name: 'Retenir comme réglages par défaut' }))

  it('écrit les réglages de transcription seulement', async () => {
    monter()
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Langue parlée' }), 'fr')
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Sensibilité du document' }), 'confidential')

    await retenir()

    await waitFor(() => expect(retenirReglagesTranscription).toHaveBeenCalledTimes(1))
    const ecrit = vi.mocked(retenirReglagesTranscription).mock.calls[0][0]
    expect(ecrit).toEqual({ langue: 'fr', sensibilite: 'confidential' })
    expect(await screen.findByRole('status')).toHaveTextContent('Réglages retenus')
  })

  it('un code de langue libre qui n\'est pas un code valide n\'est pas envoyé : la langue retenue reste vide', async () => {
    monter()
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Langue parlée' }), '__other__')
    await userEvent.type(screen.getByRole('textbox', { name: 'Code langue Whisper' }), 'français!')

    await retenir()

    await waitFor(() => expect(retenirReglagesTranscription).toHaveBeenCalledTimes(1))
    expect(vi.mocked(retenirReglagesTranscription).mock.calls[0][0].langue).toBe('')
  })

  it('un code libre valide est retenu tel quel', async () => {
    monter()
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Langue parlée' }), '__other__')
    await userEvent.type(screen.getByRole('textbox', { name: 'Code langue Whisper' }), 'PT')

    await retenir()

    await waitFor(() => expect(retenirReglagesTranscription).toHaveBeenCalledTimes(1))
    expect(vi.mocked(retenirReglagesTranscription).mock.calls[0][0].langue).toBe('pt')
  })

  it('un refus du serveur se dit, sans perdre le formulaire', async () => {
    vi.mocked(retenirReglagesTranscription).mockRejectedValue(new Error('Connexion requise.'))
    monter()

    await retenir()

    expect(await screen.findByRole('alert')).toHaveTextContent('Les réglages n’ont pas pu être retenus')
    expect(screen.getAllByText('visio.mp3')[0]).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Lancer la transcription' })).toBeEnabled()
  })
})
