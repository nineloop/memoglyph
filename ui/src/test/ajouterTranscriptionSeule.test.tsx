import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'

import type { AppConfig } from '../api'
import { LangProvider } from '../components/LangProvider'
import { TranscribePanel } from '../components/TranscribePanel'

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>()
  return { ...actual, streamJob: () => () => {} }
})

afterEach(() => vi.restoreAllMocks())

const config: AppConfig = {
    engines: ['whisper', 'mistral'], default_engine: 'whisper', default_project: 'Non classé',
    default_project_id: 'p1', whisper_model: 'Whisper', llm_model: 'MLX', max_upload_mb: 2048,
    supported_extensions: ['.wav'], diarization_available: true, llm_available: true,
    llm_providers: ['mistral', 'mlx'], local_providers: ['mlx'], llm_ready: { mlx: true, mistral: true },
}

it('dépose en local et retient les choix de transcription avec des réglages Mistral hérités', async () => {
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    if (url === '/api/compte/reglages-traitement' && !init) {
      return Response.json({ reglages: {
        fournisseur: 'mistral', langue: 'fr',
        resultats: { compte_rendu: true, titre_resume: true, locuteurs: false },
      } })
    }
    if (url === '/api/compte/reglages-traitement' && init?.method === 'PATCH') {
      return Response.json({})
    }
    if (url === '/api/transcribe') return Response.json({ job_id: 'job-1' })
    throw new Error(`Requête inattendue vers ${url}`)
  })

  const { container } = render(<LangProvider initiale="fr"><TranscribePanel config={config} onCompleted={vi.fn()} /></LangProvider>)
  await waitFor(() => expect(screen.getByRole('combobox', { name: 'Langue parlée' })).toHaveValue('fr'))
  expect(screen.queryByRole('checkbox', { name: /Résumé et thèmes|Compte rendu automatique/ })).not.toBeInTheDocument()
  expect(screen.queryByRole('radio', { name: /Mistral/ })).not.toBeInTheDocument()
  expect(screen.queryByRole('checkbox', { name: /locuteurs/i })).not.toBeInTheDocument()
  expect([...container.querySelectorAll('.job-timeline li strong')].map((titre) => titre.textContent))
    .toEqual(['Préparation', 'Transcription', 'Locuteurs', 'Finalisation'])
  await userEvent.click(screen.getByRole('button', { name: 'Retenir comme réglages par défaut' }))
  expect(fetcher).toHaveBeenCalledWith('/api/compte/reglages-traitement', expect.objectContaining({
    method: 'PATCH', body: JSON.stringify({ langue: 'fr' }),
  }))

  const fichier = new File(['audio'], 'réunion.wav', { type: 'audio/wav' })
  fireEvent.change(container.querySelector<HTMLInputElement>('input[type="file"]')!, { target: { files: [fichier] } })
  await userEvent.click(screen.getByRole('button', { name: 'Lancer la transcription' }))
  const requete = fetcher.mock.calls.find(([url]) => url === '/api/transcribe')
  const formulaire = requete?.[1]?.body as FormData
  expect(formulaire.has('engine')).toBe(false)
  expect(formulaire.get('audio_sur_ce_mac')).toBe('true')
  expect(formulaire.get('diarize')).toBe('true')
  expect(formulaire.has('report_on')).toBe(false)
  expect(formulaire.has('profile')).toBe(false)
  expect(formulaire.has('llm_provider')).toBe(false)
})

it.each([false, true])('dit où l’audio part avant le dépôt (%s ultra-confidentiel)', async (ultra) => {
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
    const chemin = String(url)
    if (chemin.startsWith('/api/compte/services?')) {
      const params = new URLSearchParams(chemin.split('?')[1])
      return Response.json({
        transcription_effective: params.get('sensitivity_level') === 'ultra_confidential' ? 'whisper' : 'mistral',
      })
    }
    if (chemin === '/api/compte/reglages-traitement') return Response.json({ reglages: null })
    if (chemin === '/api/transcribe') return Response.json({ job_id: 'job-1' })
    throw new Error(`Requête inattendue vers ${chemin}`)
  })
  const { container } = render(<LangProvider initiale="fr"><TranscribePanel
    config={{ ...config, mistral_stt_model: 'voxtral-test', sensitivity_levels: ['ultra_confidential', 'standard'] }}
    onCompleted={vi.fn()} /></LangProvider>)
  const avis = 'L’audio sera envoyé à Mistral.'
  await screen.findByText(avis, { selector: '.reglages-panel p' })
  if (ultra) {
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Sensibilité du document' }), 'ultra_confidential')
    await screen.findByText('La transcription se fait en local.', { selector: '.reglages-panel p' })
    expect(screen.queryAllByText(avis)).toHaveLength(0)
  } else {
    await userEvent.click(container.querySelector('summary')!)
    expect(screen.getByText('voxtral-test', { selector: 'dd' })).toBeVisible()
  }
  const fichier = new File(['audio'], 'réunion.wav', { type: 'audio/wav' })
  fireEvent.change(container.querySelector<HTMLInputElement>('input[type="file"]')!, { target: { files: [fichier] } })
  await userEvent.click(screen.getByRole('button', { name: 'Lancer la transcription' }))
  const formulaire = fetcher.mock.calls.find(([url]) => url === '/api/transcribe')?.[1]?.body as FormData
  expect(formulaire.has('engine')).toBe(false)
  expect(formulaire.has('audio_sur_ce_mac')).toBe(ultra)
})

it.each([
  { moteur: 'cohere', defaut: 'whisper', modele: 'Cohere Transcribe 2' },
  { moteur: 'whisper', defaut: 'cohere', modele: 'Whisper' },
])('dépose en local avec $moteur choisi dans Services', async ({ moteur, defaut, modele }) => {
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
    const chemin = String(url)
    if (chemin.startsWith('/api/compte/services?')) return Response.json({ transcription_effective: moteur })
    if (chemin === '/api/compte/reglages-traitement') return Response.json({ reglages: null })
    if (chemin === '/api/transcribe') return Response.json({ job_id: 'job-1' })
    throw new Error(`Requête inattendue vers ${chemin}`)
  })
  const { container } = render(<LangProvider initiale="fr"><TranscribePanel
    config={{ ...config, default_engine: defaut, cohere_model: 'Cohere Transcribe 2', sensitivity_levels: ['standard'] }}
    onCompleted={vi.fn()} /></LangProvider>)
  await userEvent.click(container.querySelector('summary')!)
  await screen.findByText(modele, { selector: 'dd' })
  const fichier = new File(['audio'], 'réunion.wav', { type: 'audio/wav' })
  fireEvent.change(container.querySelector<HTMLInputElement>('input[type="file"]')!, { target: { files: [fichier] } })
  await userEvent.click(screen.getByRole('button', { name: 'Lancer la transcription' }))
  const formulaire = fetcher.mock.calls.find(([url]) => url === '/api/transcribe')?.[1]?.body as FormData
  expect(formulaire.get('engine')).toBe(moteur)
  expect(formulaire.get('audio_sur_ce_mac')).toBe('true')
})
