import { render, screen, within } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import type { AppConfig } from '../api'
import { LangProvider } from '../components/LangProvider'
import { TranscribePanel } from '../components/TranscribePanel'

const config: AppConfig = {
  engines: ['whisper', 'mistral'], default_engine: 'whisper', default_project: 'Non classé', default_project_id: 'P1',
  whisper_model: 'Whisper', llm_model: 'MLX', max_upload_mb: 2048, supported_extensions: ['.wav'],
  diarization_available: true, llm_available: true,
  llm_providers: ['mistral', 'mlx'], local_providers: ['mlx'], llm_ready: { mlx: true, mistral: true },
}

it.each([
  ['fr', 'Réglages du traitement', 'La transcription se fait en local.'],
  ['en', 'Processing settings', 'Transcription runs locally.'],
] as const)('le panneau indique où la transcription se fait (%s)', (langue, titre, phrase) => {
  render(<LangProvider initiale={langue}><TranscribePanel config={config} onCompleted={vi.fn()} /></LangProvider>)
  const panneau = within(screen.getByRole('region', { name: titre }))
  expect(panneau.getByText(phrase)).toBeInTheDocument()
  expect(panneau.queryByRole('radio')).not.toBeInTheDocument()
})
