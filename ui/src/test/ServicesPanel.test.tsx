import { act, render, renderHook, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { AuthGate } from '../components/AuthGate'
import { LangProvider } from '../components/LangProvider'
import { BoutonServices } from '../components/ServicesPanel'
import { useServicesCompte } from '../lib/servicesCompte'
import { avecConfirmation } from './confirmation'

afterEach(() => vi.restoreAllMocks())

const servicesLocaux = {
  transcription: 'whisper', compte_rendu: 'mlx', assistant: 'local',
  transcription_effective: 'whisper', assistant_effectif: 'local', mistral_transcription_pret: true,
}

it.each([
  ['transcription', /^Transcription/, 'whisper', /l’audio.*Mistral.*compagnon/],
  ['assistant', /^Assistant/, 'local', /la question et des extraits/],
])('confirme %s depuis la fenêtre Services et annule sans écrire', async (champ, libelle, local, avis) => {
  const utilisateur = userEvent.setup()
  const etat = { ...servicesLocaux }
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    if (url === '/api/auth/etat') return Response.json({
      installation_requise: false, connecte: true, utilisateur: { identifiant: 'alice', admin: false },
    })
    if (url === '/api/config') return Response.json({
      llm_etats: { mlx: { lieu: 'local', etat: 'pret' }, mistral: { lieu: 'en_ligne', etat: 'pret' },
        openai: { lieu: 'en_ligne', etat: 'non_configure' } },
      llm_models: { mlx: 'Qwen3-8B', inkling: 'Inkling-2-Mini' },
      ovh_compte_rendu: { modele: 'Mistral-Small-3.2-24B-Instruct-2506', pret: true },
    })
    if (url === '/api/compte/services') {
      if (init?.method === 'PATCH') Object.assign(etat, JSON.parse(String(init.body)))
      return Response.json(etat)
    }
    throw new Error(`Requête inattendue : ${url}`)
  })
  const patchs = () => fetcher.mock.calls.filter(([, init]) => init?.method === 'PATCH').map(([, init]) => init?.body)
  render(<LangProvider initiale="fr"><AuthGate><BoutonServices /></AuthGate></LangProvider>, { wrapper: avecConfirmation })
  await utilisateur.click(await screen.findByRole('button', { name: 'Services' }))
  const fenetre = within(screen.getByRole('dialog', { name: 'Services' }))
  const service = await fenetre.findByRole('combobox', { name: libelle })
  expect(within(fenetre.getByRole('combobox', { name: /^Assistant/ })).getByRole('option', { name: /OpenAI/ })).toBeDisabled()

  await utilisateur.selectOptions(service, 'mistral')
  const confirmation = await fenetre.findByRole('alertdialog', { name: 'Utiliser Mistral en ligne' })
  expect(confirmation).toHaveTextContent(avis)
  expect(patchs()).toEqual([])
  expect(within(confirmation).getByRole('button', { name: 'Annuler' })).toHaveFocus()
  const choisir = within(confirmation).getByRole('button', { name: 'Choisir ce service' })
  await utilisateur.tab({ shift: true })
  expect(choisir).toHaveFocus()
  await utilisateur.click(choisir)
  await waitFor(() => expect(service).toHaveValue('mistral'))
  await utilisateur.selectOptions(service, local)
  await waitFor(() => expect(service).toHaveValue(local))
  expect(fenetre.queryByRole('alertdialog')).not.toBeInTheDocument()

  await utilisateur.selectOptions(service, 'mistral')
  await utilisateur.click(within(await fenetre.findByRole('alertdialog')).getByRole('button', { name: 'Annuler' }))
  expect(service).toHaveFocus()
  expect(service).toHaveValue(local)
  await utilisateur.selectOptions(service, 'mistral')
  await fenetre.findByRole('alertdialog')
  await utilisateur.keyboard('{Escape}')
  expect(fenetre.queryByRole('alertdialog')).not.toBeInTheDocument()
  expect(service).toHaveFocus()
  expect(patchs()).toEqual([JSON.stringify({ [champ]: 'mistral' }), JSON.stringify({ [champ]: local })])
  const redaction = fenetre.getByRole('combobox', { name: /^Comptes rendus/ })
  expect(within(redaction).getByRole('option', { name: 'En local' })).toHaveValue('mlx')
  const details = fenetre.getByText('Détails techniques')
  expect(details.closest('details')).not.toHaveAttribute('open')
  await utilisateur.click(details)
  expect(fenetre.getByText('Rédaction en local : Inkling')).toBeVisible()
  expect(fenetre.getByText('Rédaction en ligne : OVHcloud AI Endpoints · Mistral Small')).toBeVisible()
})

it('garde la destination au retour du focus et revient au Mac en cas d’échec', async () => {
  const etat = { ...servicesLocaux, transcription_effective: 'mistral' }
  const fetcher = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(Response.json(etat))
  let echec!: (motif: Error) => void
  fetcher.mockImplementationOnce(() => new Promise((_, rejeter) => { echec = rejeter }))
  const { result } = renderHook(() => useServicesCompte('projet', 'standard'))
  await waitFor(() => expect(result.current?.transcription_effective).toBe('mistral'))

  await act(async () => { window.dispatchEvent(new Event('focus')) })
  expect(fetcher).toHaveBeenCalledTimes(2)
  expect(result.current?.transcription_effective).toBe('mistral')
  await act(async () => { echec(new Error('Hors ligne')) })
  expect(result.current).toBeNull()
})

it.each([
  { lang: 'fr', titre: 'Services', transcription: /^Transcription/,
    aide: 'Cohere par défaut. Whisper prend le relais pour les autres langues, ou si Cohere n’est pas installé.' },
  { lang: 'en', titre: 'Processing services', transcription: /^Audio transcription/,
    aide: 'Cohere by default. Whisper takes over for other languages, or if Cohere is not installed.' },
] as const)('retient Cohere comme moteur local depuis Services ($lang)', async ({ lang, titre, transcription, aide }) => {
  const utilisateur = userEvent.setup()
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    if (url === '/api/auth/etat') return Response.json({
      installation_requise: false, connecte: true, utilisateur: { identifiant: 'alice', admin: false },
    })
    if (url === '/api/config') return Response.json({})
    if (url === '/api/compte/services') return Response.json(init?.method === 'PATCH'
      ? { ...servicesLocaux, transcription: 'cohere', transcription_effective: 'cohere' }
      : servicesLocaux)
    throw new Error(`Requête inattendue : ${url}`)
  })
  render(<LangProvider initiale={lang}><AuthGate><BoutonServices /></AuthGate></LangProvider>, { wrapper: avecConfirmation })
  await utilisateur.click(await screen.findByRole('button', { name: titre }))
  const fenetre = within(screen.getByRole('dialog', { name: titre }))
  const choix = await fenetre.findByRole('combobox', { name: transcription })
  expect(within(choix).getByRole('option', { name: /^Whisper$/ })).toHaveValue('whisper')
  expect(within(choix).getByRole('option', { name: /^Cohere$/ })).toHaveValue('cohere')
  await utilisateur.selectOptions(choix, 'cohere')
  await waitFor(() => expect(choix).toHaveValue('cohere'))
  expect(fenetre.queryByRole('alertdialog')).not.toBeInTheDocument()
  expect(fenetre.getByText(aide)).toBeVisible()
  expect(fetcher).toHaveBeenCalledWith('/api/compte/services', expect.objectContaining({
    method: 'PATCH', body: JSON.stringify({ transcription: 'cohere' }),
  }))
})
