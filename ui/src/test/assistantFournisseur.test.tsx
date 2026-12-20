import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'

import { AskPanel } from '../components/AskPanel'
import { LangProvider } from '../components/LangProvider'

afterEach(() => vi.restoreAllMocks())

it('laisse le serveur choisir le modèle local même si Mistral est retenu pour les comptes rendus', async () => {
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
    if (url === '/api/compte/services') {
      return Response.json({ compte_rendu: 'mistral', assistant: 'local', assistant_effectif: 'local' })
    }
    if (url === '/api/ask') return Response.json({ answer: 'Réponse', sources: [] })
    throw new Error(`Requête inattendue vers ${url}`)
  })

  render(<LangProvider initiale="fr"><AskPanel viewScope="project-id" scopeLabel="Client" /></LangProvider>)
  await userEvent.type(screen.getByPlaceholderText('Poser une question sur vos transcripts…'), 'Question')
  await userEvent.click(screen.getByRole('button', { name: 'Demander' }))

  expect(fetcher.mock.calls.filter(([url]) => url === '/api/ask')).toHaveLength(1)
  expect(fetcher).toHaveBeenCalledWith('/api/ask', expect.objectContaining({
    method: 'POST',
    body: JSON.stringify({ question: 'Question', scope: { mode: 'project', project_id: 'project-id' } }),
  }))
})

it('relit le nouveau service à chaque question et retombe en local quand il est indisponible', async () => {
  let effectif = 'mistral'
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
    if (url === '/api/compte/services') {
      return Response.json({ compte_rendu: 'mlx', assistant: 'mistral', assistant_effectif: effectif })
    }
    if (url === '/api/ask') return Response.json({ answer: 'Réponse', sources: [] })
    throw new Error(`Requête inattendue vers ${url}`)
  })
  render(<LangProvider initiale="fr"><AskPanel viewScope="project-id" scopeLabel="Client" /></LangProvider>)
  const champ = screen.getByPlaceholderText('Poser une question sur vos transcripts…')
  await userEvent.type(champ, 'Question')
  await userEvent.click(screen.getByRole('button', { name: 'Demander' }))
  expect(fetcher).toHaveBeenCalledWith('/api/ask', expect.objectContaining({
    method: 'POST',
    body: JSON.stringify({ question: 'Question', scope: { mode: 'project', project_id: 'project-id' },
      llm_provider: 'mistral', service_du_compte: true }),
  }))
  expect(screen.getByText('L’assistant répond en ligne avec Mistral.')).toBeInTheDocument()

  effectif = 'local'
  await userEvent.clear(champ)
  await userEvent.type(champ, 'Autre question')
  await userEvent.click(screen.getByRole('button', { name: 'Demander' }))
  expect(fetcher).toHaveBeenCalledWith('/api/ask', expect.objectContaining({
    method: 'POST',
    body: JSON.stringify({ question: 'Autre question', scope: { mode: 'project', project_id: 'project-id' } }),
  }))
})
