// La liste vide propose Transcrire un enregistrement.
// Le test vérifie toujours le clic et l’absence de l’action dans le contexte où elle est indisponible.
// Les noms accessibles avec guillemets et la légende de Rédiger suivent le catalogue.
// L’insécable vaut aussi en ARIA, et le rôle, l’ordre, le nom et la description restent vérifiés.
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'

import type { AppConfig, LibraryItem, Meeting, Traitement } from '../api'
import { ErreurAvecCode, archiveMeeting, getCloudUltra, getConfig, getLanguages, getMeetings,
  getReglagesTraitement, getTranscript, lancerCompteRendu, lancerRelanceVoix, moveMeeting, relancerTraitement } from '../api'
import { LibraryPanel } from '../components/LibraryPanel'
import { LangProvider } from '../components/LangProvider'
import { AudioProvider } from '../audio/AudioProvider'
import { TraitementsContext } from '../lib/traitementsContext'
import { PartageContext } from '../lib/partage'
import { translate } from '../lib/i18n'
import { aucuneFenetreDeConfirmation, avecConfirmation, confirmer as confirmerLaFenetre, fenetreDeConfirmation, phraseDeLaFenetre, refuser } from './confirmation'


vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>()
  return {
    ...actual,
    getCloudUltra: vi.fn(),
    getConfig: vi.fn(),
    getReglagesTraitement: vi.fn(),
    getLanguages: vi.fn(),
    getMeetings: vi.fn(),
    getTranscript: vi.fn(),
    lancerCompteRendu: vi.fn(),
    lancerRelanceVoix: vi.fn(),
    moveMeeting: vi.fn(),
    archiveMeeting: vi.fn(),
    relancerTraitement: vi.fn(),
  }
})


const transcript: LibraryItem = {
  name: 'meeting.md', id: 'document-id', meeting_id: 'meeting-id', project_id: 'project-id',
  title: 'Réunion test', date: '2026-07-21', duration: '00:10:00', language: 'fr',
  engine: 'whisper', source: 'audio.mp3', project: 'Non classé', diarization: true,
  profiled: false, n_speakers: 2, type: null, source_transcript: null,
  source_document_id: null, warnings: 0, size: 100, modified: 10,
}

const report: LibraryItem = {
  ...transcript,
  name: 'meeting-cr.md', id: 'report-id', title: 'Compte-rendu', type: 'report',
  diarization: false, source_transcript: transcript.name, source_document_id: transcript.id,
}

const meeting: Meeting = {
  id: 'meeting-id', title: transcript.title, project_id: 'project-id', project: 'Non classé',
  source: transcript.source, date: transcript.date, generated_at: null, modified: 10,
  duration: transcript.duration, language: transcript.language, diarization: true,
  profiled: false, n_speakers: 2, transcripts: [transcript], reports: [report],
  preferred_transcript: transcript, quality_reservations: [],
}

const sansVoix = { ...transcript, diarization: false, n_speakers: null }
const aRelancer: Meeting = {
  ...meeting, diarization: false, n_speakers: null, transcripts: [sansVoix], reports: [],
  preferred_transcript: sansVoix, voix_a_refaire: true, relance_voix_possible: true,
}

const suiviVoix: Traitement = {
  id: 'relance-1', document_id: 'document-id', nature: 'relance-voix', statut: 'pending', etat_file: 'en_attente',
  en_attente: true, progression: 0, titre: 'Réunion test', projet_id: 'project-id', projet_nom: 'Non classé',
  etape: null, etapes: 2, message_code: null, message_params: {}, debut: 15, meeting: null,
  erreur: null, erreur_code: null, erreur_params: {},
}

async function ligneDe(titre: string) {
  const lien = await screen.findByRole('link', { name: translate('fr', 'library.open.aria', { titre }) })
  return lien.closest('li') as HTMLLIElement
}

function ecranVoix(traitements: Traitement[], ouvrir = true, rafraichir = vi.fn()) {
  return (
    <TraitementsContext.Provider value={{ liste: { traitements, actifs: 0, en_attente: 0 }, rafraichir, suivre: vi.fn() }}>
      <LibraryPanel reloadKey={0} viewScope="all" openMeetingId={ouvrir ? meeting.id : undefined} />
    </TraitementsContext.Provider>
  )
}

beforeEach(() => {
  localStorage.clear() // pas de « reprendre » fuité d'un test à l'autre
  // `clear()` efface aussi la langue de référence posée par `setup.ts` : sans
  // elle, le panneau (désormais i18n) retomberait sur l'`en-US` de jsdom et
  // les libellés français attendus ici deviendraient anglais.
  localStorage.setItem('memoglyph.lang', 'fr')
  vi.mocked(getLanguages).mockResolvedValue(['fr'])
  vi.mocked(getCloudUltra).mockResolvedValue({ autorise: false, modifie_le: null })
  vi.mocked(getReglagesTraitement).mockResolvedValue({ reglages: null })
  vi.mocked(getConfig).mockResolvedValue({
    llm_providers: ['mlx', 'mistral'], local_providers: ['mlx'], llm_ready: { mlx: true, mistral: true },
    llm_models: { mlx: 'Modèle local', mistral: 'Modèle en ligne' },
  } as unknown as AppConfig)
  vi.mocked(getMeetings).mockResolvedValue([meeting])
  vi.mocked(moveMeeting).mockResolvedValue(meeting)
  vi.mocked(getTranscript).mockResolvedValue({
    name: 'meeting-cr.md', meta: { type: 'report' }, body: '# Compte-rendu', content: '# Compte-rendu',
  })
})


const projects = [
  { id: 'project-id', project: 'Non classé', name: 'Non classé', kind: 'inbox' as const, count: 1 },
  { id: 'climate-id', project: 'Climat', name: 'Climat', kind: 'regular' as const, count: 0 },
]


it('aligne les métadonnées et garde les actions destructives dans un menu', async () => {
  const user = userEvent.setup()
  render(
    <LibraryPanel
      reloadKey={0}
      viewScope="project-id"
      projects={projects}
    />,
  )

  expect(await screen.findByRole('heading', { name: 'Réunions' })).toBeInTheDocument()
  expect(screen.getByText('21/07/2026')).toBeInTheDocument()
  expect(screen.getByText('10 min')).toBeInTheDocument()
  expect(screen.getByText('2 voix')).toBeInTheDocument()
  const ligne = within(await ligneDe('Réunion test'))
  expect(ligne.getByRole('button', { name: 'Régénérer' })).toBeVisible()
  expect(ligne.queryByText('Avec compte rendu')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Archiver la réunion' })).not.toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: translate('fr', 'library.actions.aria', { titre: 'Réunion test' }) }))
  expect(screen.getByRole('button', { name: 'Archiver la réunion' })).toBeInTheDocument()
  await waitFor(() => expect(getMeetings).toHaveBeenCalledWith(expect.objectContaining({
    viewScope: 'project-id',
  })))
})


it('signale seulement les réunions dont tous les transcripts publiés sont sans voix', async () => {
  const sansVoix = { ...transcript, diarization: false, n_speakers: null }
  vi.mocked(getMeetings).mockResolvedValue([
    { ...meeting, id: 'sans-voix', title: 'Sans voix', transcripts: [sansVoix], preferred_transcript: sansVoix, n_speakers: null },
    { ...meeting, id: 'avec-voix', title: 'Avec voix', transcripts: [sansVoix, transcript] },
    { ...meeting, id: 'sans-transcript', title: 'Sans transcript', transcripts: [], preferred_transcript: null },
  ])
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)

  expect(within(await ligneDe('Sans voix')).getByText('Voix à refaire')).toBeInTheDocument()
  expect(within(await ligneDe('Avec voix')).queryByText('Voix à refaire')).not.toBeInTheDocument()
  expect(within(await ligneDe('Sans transcript')).queryByText('Voix à refaire')).not.toBeInTheDocument()
})

it('affiche les trois marques de l’API sans lire le compte rendu ni dévoiler la cause de l’échec', async () => {
  vi.mocked(getTranscript).mockClear()
  vi.mocked(getMeetings).mockResolvedValue([
    { ...meeting, id: 'marquee', title: 'Réunion marquée', sensitivity: 'standard',
      sensitivity_effective: 'ultra_confidential', report_error: 'Détail réservé à Info', citations_a_verifier: 2 },
    { ...meeting, id: 'ancienne', title: 'Ancien compte rendu', sensitivity_effective: 'standard',
      report_error: null, citations_a_verifier: 0, quality_reservations: [{ document_id: report.id, name: report.name, count: 8 }] },
    { ...meeting, id: 'inconnu', title: 'Total inconnu', report_error: null, citations_a_verifier: null },
  ])
  render(<LibraryPanel reloadKey={0} viewScope="project-id" />)

  const marquee = within(await ligneDe('Réunion marquée'))
  expect(marquee.getByText('Ultra-confidentiel')).toBeVisible()
  expect(marquee.getByText('Compte rendu à refaire')).toBeVisible()
  expect(marquee.getByText('2 à vérifier')).toBeVisible()
  expect(marquee.queryByText('Détail réservé à Info')).not.toBeInTheDocument()
  expect(marquee.getByRole('link')).toHaveAccessibleDescription(/Compte rendu à refaire.*Ultra-confidentiel.*2 à vérifier/)
  for (const titre of ['Ancien compte rendu', 'Total inconnu']) {
    const simple = within(await ligneDe(titre))
    expect(simple.queryByText(/à vérifier|Compte rendu à refaire|Ultra-confidentiel/)).not.toBeInTheDocument()
  }
  expect(getTranscript).not.toHaveBeenCalled()
})

it('explique la politique ultra-confidentielle dans Rédiger et laisse le modèle local disponible', async () => {
  vi.mocked(getMeetings).mockResolvedValue([{
    ...meeting, reports: [], sensitivity: 'standard', sensitivity_effective: 'ultra_confidential',
  }])
  render(<LibraryPanel reloadKey={0} viewScope="project-id" />, { wrapper: avecConfirmation })
  await userEvent.click(within(await ligneDe('Réunion test')).getByRole('button', { name: 'Rédiger' }))

  const panneau = within(screen.getByRole('region', { name: 'Rédiger le compte rendu' }))
  expect(panneau.getByText('En local seulement, sauf accord du propriétaire.')).toBeVisible()
  expect(await panneau.findByRole('radio', { name: /^(En local|Local)$/ })).toBeChecked()
  expect(panneau.getByRole('radio', { name: /Mistral/ })).toBeDisabled()
  expect(panneau.getByRole('group', { name: 'Où le rédiger' })).toHaveAccessibleDescription(/sauf accord du propriétaire/)
})

it('propose de régénérer après une première rédaction en échec', async () => {
  vi.mocked(getMeetings).mockResolvedValue([{ ...meeting, reports: [], report_error: 'Échec fictif' }])
  render(<LibraryPanel reloadKey={0} viewScope="project-id" />, { wrapper: avecConfirmation })

  const ligne = within(await ligneDe('Réunion test'))
  await userEvent.click(ligne.getByRole('button', { name: 'Régénérer' }))
  expect(screen.getByRole('region', { name: 'Régénérer le compte rendu' })).toBeVisible()
})

it('filtre par présence de compte rendu sans charger son contenu ni dupliquer les réunions', async () => {
  const user = userEvent.setup()
  vi.mocked(getMeetings).mockResolvedValue([meeting, { ...aRelancer, id: 'b', title: 'Sans rapport' }])
  const confidentiel = 'Extrait du rapport à ne jamais afficher dans la liste'
  vi.mocked(getTranscript).mockResolvedValue({ name: report.name, body: confidentiel, content: confidentiel, meta: {} })
  render(<LibraryPanel reloadKey={0} viewScope="project-id" />)

  const filtre = screen.getByRole('group', { name: 'Présence d’un compte rendu' })
  expect(await ligneDe('Réunion test')).toBeInTheDocument()
  expect(await ligneDe('Sans rapport')).toBeInTheDocument()
  await user.click(within(filtre).getByRole('button', { name: 'Sans compte rendu' }))
  expect(screen.queryByRole('link', { name: /Réunion test/ })).not.toBeInTheDocument()
  expect(await ligneDe('Sans rapport')).toBeInTheDocument()
  await user.click(within(filtre).getByRole('button', { name: 'Avec compte rendu' }))
  expect(screen.queryByRole('link', { name: /Sans rapport/ })).not.toBeInTheDocument()
  expect(await ligneDe('Réunion test')).toBeInTheDocument()
  await user.click(within(filtre).getByRole('button', { name: 'Toutes' }))
  expect(screen.getAllByRole('link', { name: /Ouvrir la réunion/ })).toHaveLength(2)
  expect(screen.queryByText(confidentiel)).not.toBeInTheDocument()
  expect(getTranscript).not.toHaveBeenCalled()
  expect(screen.queryByRole('button', { name: 'Avec locuteurs' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Analysé' })).not.toBeInTheDocument()
})

it.each([
  { donnees: aRelancer, action: 'Rédiger', titre: 'Rédiger le compte rendu', lancement: 'Rédiger ce compte rendu' },
  { donnees: meeting, action: 'Régénérer', titre: 'Régénérer le compte rendu', lancement: 'Régénérer ce compte rendu' },
])('ouvre le panneau existant avec $action et demande une action avant l’envoi', async ({ donnees, action, titre, lancement }) => {
  const user = userEvent.setup()
  vi.mocked(getMeetings).mockResolvedValue([{ ...donnees, sensitivity: 'ultra_confidential' }])
  vi.mocked(getTranscript).mockResolvedValue({
    name: transcript.name, body: '[00:00:01] Phrase.', content: '', meta: { sensitivity: 'ultra_confidential' },
  })
  vi.mocked(lancerCompteRendu).mockResolvedValue({ job_id: 'test-rapport' })
  render(<LibraryPanel reloadKey={0} viewScope="project-id" />)

  const actionDeLigne = within(await ligneDe('Réunion test')).getByRole('button', { name: action })
  await user.click(actionDeLigne)
  expect(screen.getByRole('region', { name: titre })).toBeVisible()
  expect(screen.getByRole('button', { name: 'Fermer' })).toHaveFocus()
  await user.keyboard('{Escape}')
  expect(screen.queryByRole('region', { name: titre })).not.toBeInTheDocument()
  expect(actionDeLigne).toHaveFocus()
  await user.click(actionDeLigne)
  const panneau = screen.getByRole('region', { name: titre })
  expect(await ligneDe('Réunion test')).toBeInTheDocument()
  expect(getTranscript).not.toHaveBeenCalledWith(report.name, expect.anything())
  const bouton = await within(panneau).findByRole('button', { name: lancement })
  const radios = within(panneau).getAllByRole('radio') as HTMLInputElement[]
  expect(radios.find((radio) => radio.value === 'mlx')).toBeChecked()
  expect(radios.find((radio) => radio.value === 'mistral')).toBeDisabled()
  expect(lancerCompteRendu).not.toHaveBeenCalled()
  await user.click(bouton)
  expect(lancerCompteRendu).toHaveBeenCalledExactlyOnceWith(transcript.name, 'project-id', 'mlx')
})

it('retrouve l’état d’une rédaction depuis l’identifiant d’une autre version de la réunion', async () => {
  const autre = { ...transcript, id: 'version', name: 'version.md' }
  vi.mocked(getMeetings).mockResolvedValue([{ ...meeting, transcripts: [transcript, autre] }])
  const enAttente = { ...suiviVoix, nature: 'compte-rendu', document_id: autre.id }
  const vue = render(ecranVoix([enAttente], false))
  const ligne = await ligneDe('Réunion test')
  expect(within(ligne).getByText('Rédaction en attente')).toBeInTheDocument()
  expect(within(ligne).queryByRole('button', { name: 'Régénérer' })).not.toBeInTheDocument()
  vue.rerender(ecranVoix([{ ...enAttente, statut: 'running', etat_file: 'en_cours', en_attente: false }], false))
  expect(within(ligne).getByText('Rédaction en cours')).toBeInTheDocument()
})

it.each(['compte-rendu', 'relance-voix'] as const)(
  'garde le modèle choisi et le focus pendant et après la fin d’un autre traitement (%s)',
  async (nature) => {
    const user = userEvent.setup()
    const autre = { ...suiviVoix, id: 'autre-traitement', document_id: 'autre-document', nature }
    const recharge = enAttente<Meeting[]>()
    vi.mocked(getMeetings).mockResolvedValueOnce([aRelancer]).mockReturnValueOnce(recharge.promesse)
    const vue = render(ecranVoix([autre], false))
    await user.click(within(await ligneDe('Réunion test')).getByRole('button', { name: 'Rédiger' }))
    const panneau = screen.getByRole('region', { name: 'Rédiger le compte rendu' })
    const fournisseur = await within(panneau).findByRole('radio', { name: /Mistral/ })
    await user.click(fournisseur)
    expect(fournisseur).toBeChecked()
    const recherche = screen.getByRole('button', { name: 'Trier et filtrer' })
    recherche.focus()
    expect(recherche).toHaveFocus()

    vue.rerender(ecranVoix([{ ...autre, statut: 'done', etat_file: 'termine', en_attente: false }], false))
    await waitFor(() => expect(getMeetings).toHaveBeenCalledTimes(2))
    expect(screen.getByRole('region', { name: 'Rédiger le compte rendu' })).toBe(panneau)
    expect(fournisseur).toBeChecked()
    expect(recherche).toHaveFocus()

    await act(async () => { recharge.resoudre([{ ...aRelancer }]) })
    expect(screen.getByRole('region', { name: 'Rédiger le compte rendu' })).toBe(panneau)
    expect(fournisseur).toBeChecked()
    expect(recherche).toHaveFocus()
  },
)

it.each([true, false])('ferme le panneau à la fin de son propre compte rendu (focus dans le panneau : %s)', async (focusDansLePanneau) => {
  const user = userEvent.setup()
  const propre = { ...suiviVoix, id: 'redaction-lancee-ici', nature: 'compte-rendu' as const }
  vi.mocked(lancerCompteRendu).mockResolvedValue({ job_id: propre.id })
  vi.mocked(getMeetings).mockResolvedValueOnce([aRelancer]).mockResolvedValueOnce([meeting])
  const vue = render(ecranVoix([], false))
  const ligne = within(await ligneDe('Réunion test'))
  await user.click(ligne.getByRole('button', { name: 'Rédiger' }))
  const panneau = screen.getByRole('region', { name: 'Rédiger le compte rendu' })
  await user.click(await within(panneau).findByRole('button', { name: 'Rédiger ce compte rendu' }))
  const recherche = screen.getByRole('button', { name: 'Trier et filtrer' })
  const focusInitial = focusDansLePanneau ? await within(panneau).findByRole('button', { name: 'Suivre' }) : recherche
  focusInitial.focus()
  expect(focusInitial).toHaveFocus()

  vue.rerender(ecranVoix([{ ...propre, statut: 'done', etat_file: 'termine', en_attente: false }], false))
  const declencheur = await ligne.findByRole('button', { name: 'Régénérer' })
  expect(panneau).not.toBeInTheDocument()
  expect(focusDansLePanneau ? declencheur : recherche).toHaveFocus()
})

it('rend accessibles les réunions partagées sans action d’écriture dans la liste', async () => {
  vi.mocked(getMeetings).mockResolvedValue([meeting, { ...aRelancer, id: 'partage', title: 'Réunion partagée' }])
  render(<PartageContext.Provider value={{ lectureSeule: true, peutPartager: () => false }}>
    <LibraryPanel reloadKey={0} viewScope="shared" />
  </PartageContext.Provider>)

  expect(within(await ligneDe('Réunion test')).getByText('Avec compte rendu')).toBeVisible()
  expect(within(await ligneDe('Réunion partagée')).getByText('Sans compte rendu')).toBeVisible()
  for (const nom of ['Rédiger', 'Régénérer', 'Relancer les voix']) {
    expect(screen.queryByRole('button', { name: nom })).not.toBeInTheDocument()
  }
})

it('place l’échec du lancement de la relance sous les métadonnées et les actions', async () => {
  const user = userEvent.setup()
  vi.mocked(getMeetings).mockResolvedValue([aRelancer])
  vi.mocked(lancerRelanceVoix).mockRejectedValue(new Error('panne'))
  render(ecranVoix([], false))

  const ligne = await ligneDe('Réunion test')
  await user.click(within(ligne).getByRole('button', { name: 'Relancer les voix' }))
  const erreur = await within(ligne).findByRole('alert')
  expect(erreur.parentElement).toBe(ligne)
  expect(erreur).toHaveTextContent('La relance des voix n’a pas été lancée.')
  expect(ligne.lastElementChild).toBe(erreur)
})

it('dépose depuis le bandeau, retrouve les états du transcript après réouverture et recharge le texte diarisé', async () => {
  const user = userEvent.setup()
  const rafraichir = vi.fn()
  const autre = { ...sansVoix, id: 'autre-document', name: 'version.md' }
  vi.mocked(getMeetings).mockResolvedValue([{ ...aRelancer, transcripts: [autre, sansVoix] }])
  vi.mocked(getTranscript).mockResolvedValue({
    name: sansVoix.name, meta: {}, body: '[00:00:01] Phrase conservée.', content: '',
  })
  vi.mocked(lancerRelanceVoix).mockResolvedValue({ job_id: suiviVoix.id })
  const ancien = { ...suiviVoix, id: 'autre-relance', document_id: autre.id }
  const vue = render(ecranVoix([ancien], true, rafraichir))

  await user.click(await screen.findByRole('button', { name: 'Relancer' }))
  expect(lancerRelanceVoix).toHaveBeenCalledExactlyOnceWith(sansVoix.name, 'project-id')
  expect(rafraichir).toHaveBeenCalledOnce()
  expect(screen.getByText('Voix en attente')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Relancer' })).not.toBeInTheDocument()
  expect(screen.getByText('Phrase conservée.')).toBeVisible()

  vue.unmount()
  const echecRecent = { ...suiviVoix, id: 'relance-2', etat_file: 'echec', statut: 'error',
    debut: suiviVoix.debut + 1, en_attente: false } as const
  const reprise = render(ecranVoix([suiviVoix, echecRecent]))
  expect(await screen.findByText('Voix en attente')).toBeInTheDocument()
  const actif = { ...suiviVoix, etat_file: 'en_cours', statut: 'running', en_attente: false } as const
  reprise.rerender(ecranVoix([actif, echecRecent]))
  expect(screen.getByText('Voix en cours')).toBeInTheDocument()
  // À la réouverture, le bandeau peut s’afficher avant le chargement du transcript.
  expect(await screen.findByText('Phrase conservée.')).toBeVisible()

  const diarise = { ...transcript, modified: 18 }
  vi.mocked(getMeetings).mockResolvedValue([{ ...aRelancer, voix_a_refaire: false, diarization: true,
    preferred_transcript: diarise, transcripts: [diarise], relance_voix_possible: false }])
  vi.mocked(getTranscript).mockResolvedValue({
    name: transcript.name, meta: { diarization: true }, body: '**Speaker 1** [00:00:01] Phrase conservée.', content: '',
  })
  reprise.rerender(ecranVoix([{ ...actif, etat_file: 'termine', statut: 'done' }, echecRecent]))
  expect(await screen.findByText('Les voix ont été séparées.')).toBeInTheDocument()
  expect(await screen.findAllByText('Locuteur 1')).not.toHaveLength(0)
  expect(screen.getByText('Phrase conservée.')).toBeVisible()
  expect(screen.queryByText('Voix en cours')).not.toBeInTheDocument()
  expect(screen.queryByText('Voix à refaire')).not.toBeInTheDocument()
})

it.each([
  ['voices.redo.audioMissing', 'L’enregistrement d’origine n’est plus là.'],
  ['voices.redo.timestamps', 'Le transcript n’a pas d’heures.'],
  ['voices.redo.setup', 'Le modèle des voix n’est pas installé.'],
  ['voices.redo.readOnly', null],
])('affiche la raison %s, sans action', async (code, raison) => {
  vi.mocked(getMeetings).mockResolvedValue([{ ...aRelancer, relance_voix_possible: false, relance_voix_indisponible: code }])
  render(ecranVoix([]))
  const titre = await screen.findByText('Voix à refaire')
  expect(screen.queryByRole('button', { name: 'Relancer' })).not.toBeInTheDocument()
  if (raison) expect(screen.getByText(raison)).toBeVisible()
  else expect(titre.parentElement).toHaveTextContent(/^Voix à refaire$/)
})

it('respecte l’état du serveur pour un transcript provisoire, dans la liste et dans la réunion', async () => {
  const user = userEvent.setup()
  vi.mocked(getMeetings).mockResolvedValue([{ ...aRelancer, voix_a_refaire: false, relance_voix_possible: false }])
  render(ecranVoix([], false))
  const ligne = await ligneDe('Réunion test')
  expect(within(ligne).queryByText('Voix à refaire')).not.toBeInTheDocument()
  await user.click(within(ligne).getByRole('link', { name: translate('fr', 'library.open.aria', { titre: 'Réunion test' }) }))
  expect(screen.queryByText('Voix à refaire')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Relancer' })).not.toBeInTheDocument()
})

it('montre le nouvel échec et relance au clavier depuis la ligne', async () => {
  const user = userEvent.setup()
  vi.mocked(getMeetings).mockResolvedValue([aRelancer])
  vi.mocked(lancerRelanceVoix).mockResolvedValue({ job_id: 'nouvelle-relance' })
  const echec = { ...suiviVoix, en_attente: false, etat_file: 'echec', statut: 'error',
    erreur_code: 'voices.redo.noVoices' } as const
  const vue = render(ecranVoix([echec]))
  expect(await screen.findByText('Aucune voix n’a été trouvée dans le transcript.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Relancer' })).toBeVisible()
  vue.unmount()
  render(ecranVoix([echec], false))
  const ligne = await screen.findByRole('link', { name: translate('fr', 'library.open.aria', { titre: 'Réunion test' }) })
  expect(within(ligne).queryByRole('button')).not.toBeInTheDocument()
  ligne.focus()
  await user.tab()
  expect(screen.getByRole('button', { name: 'Relancer les voix' })).toHaveFocus()
  await user.keyboard('{Enter}')
  expect(lancerRelanceVoix).toHaveBeenCalledWith(sansVoix.name, 'project-id')
  expect(ligne).toHaveFocus()
  expect(screen.getByText('Voix en attente')).toBeInTheDocument()
})

it('reprend le même travail interrompu au lieu de créer un doublon', async () => {
  const user = userEvent.setup()
  vi.mocked(getMeetings).mockResolvedValue([aRelancer])
  vi.mocked(relancerTraitement).mockResolvedValue()
  render(ecranVoix([{ ...suiviVoix, etat_file: 'a_reprendre', statut: 'error', en_attente: false }]))
  await user.click(await screen.findByRole('button', { name: 'Relancer' }))
  expect(relancerTraitement).toHaveBeenCalledExactlyOnceWith(suiviVoix.id)
})

it('classe les réunions de Non classé depuis le menu', async () => {
  const user = userEvent.setup()
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)

  const classify = await screen.findByRole('button', { name: translate('fr', 'library.actions.aria', { titre: 'Réunion test' }) })
  await user.click(classify)
  const destination = screen.getByRole('combobox', { name: translate('fr', 'library.menu.classify.aria', { titre: 'Réunion test' }) })
  await user.selectOptions(destination, 'climate-id')

  await waitFor(() => expect(moveMeeting).toHaveBeenCalledWith('meeting-id', 'climate-id', 'project-id'))
})


it('rend l’état vide actionnable et le chargement perceptible', async () => {
  const user = userEvent.setup()
  const onTranscrire = vi.fn()
  vi.mocked(getMeetings).mockResolvedValueOnce([])
  const { rerender } = render(
    <LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} onTranscrire={onTranscrire} />,
  )

  await user.click(await screen.findByRole('button', { name: 'Transcrire un enregistrement' }))
  expect(onTranscrire).toHaveBeenCalledOnce()

  vi.mocked(getMeetings).mockReturnValueOnce(new Promise(() => {}))
  rerender(<LibraryPanel reloadKey={1} viewScope="project-id" projects={projects} />)
  expect(screen.getByLabelText('Chargement des réunions')).toBeInTheDocument()
})


it('présente le nom de source comme titre humain quand le titre stocké est un slug', async () => {
  vi.mocked(getMeetings).mockResolvedValueOnce([{
    ...meeting,
    title: 'weekly-team-sync',
    source: 'Weekly Team Sync.mp4',
  }])
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)

  expect(await screen.findByText('Weekly Team Sync')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: translate('fr', 'library.open.aria', { titre: 'Weekly Team Sync' }) })).toBeVisible()
})


it('ouvre directement la réunion du document qui vient d’être créé', async () => {
  const opened = vi.fn()
  render(
    <LibraryPanel
      reloadKey={0}
      viewScope="project-id"
      projects={projects}
      openDocumentName="meeting.md"
      onInitialMeetingOpened={opened}
    />,
  )

  expect(await screen.findByRole('heading', { name: 'Réunion test', level: 1 })).toBeInTheDocument()
  expect(opened).toHaveBeenCalledOnce()
})


it('ne laisse pas une ancienne portée écraser la bibliothèque courante', async () => {
  let resolveOld!: (value: Meeting[]) => void
  let resolveNew!: (value: Meeting[]) => void
  vi.mocked(getMeetings)
    .mockReturnValueOnce(new Promise((resolve) => { resolveOld = resolve }))
    .mockReturnValueOnce(new Promise((resolve) => { resolveNew = resolve }))

  const { rerender } = render(
    <LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />,
  )
  await waitFor(() => expect(getMeetings).toHaveBeenCalledWith(
    expect.objectContaining({ viewScope: 'project-id' }),
  ))
  rerender(<LibraryPanel reloadKey={0} viewScope="climate-id" projects={projects} />)
  await waitFor(() => expect(getMeetings).toHaveBeenCalledWith(
    expect.objectContaining({ viewScope: 'climate-id' }),
  ))

  await act(async () => resolveNew([
    { ...meeting, id: 'new', title: 'Réunion nouvelle', project_id: 'climate-id' },
  ]))
  expect(await screen.findByText('Réunion nouvelle')).toBeInTheDocument()
  await act(async () => resolveOld([{ ...meeting, id: 'old', title: 'Réunion ancienne' }]))

  await waitFor(() => {
    expect(screen.queryByText('Réunion ancienne')).not.toBeInTheDocument()
    expect(screen.getByText('Réunion nouvelle')).toBeInTheDocument()
  })
})


it('offre de reprendre la dernière écoute et ouvre la réunion au clic', async () => {
  // État honnête côté client : une écoute mémorisée pour un document VISIBLE ici.
  localStorage.setItem('memoglyph.recent', JSON.stringify({
    name: 'meeting.md', scope: 'project-id', title: 'Réunion test', at: 125,
  }))
  const user = userEvent.setup()
  render(
    <AudioProvider>
      <LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />
    </AudioProvider>,
  )

  const hero = await screen.findByRole('button', {
    name: translate('fr', 'library.resume.aria', { titre: 'Réunion test', temps: '2:05' }),
  })
  await user.click(hero)
  // La réunion s'ouvre : son en-tête de niveau 1 apparaît.
  expect(await screen.findByRole('heading', { name: 'Réunion test', level: 1 })).toBeInTheDocument()
})


it('ne propose pas de reprendre une écoute absente de la portée courante', async () => {
  localStorage.setItem('memoglyph.recent', JSON.stringify({
    name: 'document-fantome.md', scope: 'project-id', title: 'Ailleurs', at: 90,
  }))
  render(
    <AudioProvider>
      <LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />
    </AudioProvider>,
  )

  await screen.findByRole('heading', { name: 'Réunions' })
  expect(screen.queryByText('Reprendre l\'écoute')).not.toBeInTheDocument()
})


it('présente un menu de projets en vue globale et ouvre les liens au clic', async () => {
  const onSelectProject = vi.fn()
  const user = userEvent.setup()
  render(
    <LibraryPanel reloadKey={0} viewScope="all" projects={projects} onSelectProject={onSelectProject} />,
  )

  await screen.findByRole('heading', { name: 'Réunions' })
  await user.click(screen.getByRole('button', { name: 'Tous mes projets' }))
  const menu = screen.getByRole('dialog', { name: 'Projets' })
  const projet = within(menu).getByRole('link', { name: /Climat/ })
  expect(projet).toHaveAttribute('href', '?vue=library&projet=climate-id')
  await user.click(projet)
  expect(onSelectProject).toHaveBeenCalledWith('climate-id')
})


it('ne montre pas la galerie de projets dans un projet précis', async () => {
  render(
    <LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} onSelectProject={vi.fn()} />,
  )

  await screen.findByRole('heading', { name: 'Réunions' })
  expect(screen.queryByRole('region', { name: 'Projets' })).not.toBeInTheDocument()
})


// ---------- en-tête de projet, Rafraîchir, fil d'Ariane ----------

it('Rafraîchir recharge la liste SANS recharger la page', async () => {
  const user = userEvent.setup()
  const onChanged = vi.fn()
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} onChanged={onChanged} />)
  await screen.findByText('21/07/2026')

  await user.click(screen.getByRole('button', { name: 'Trier et filtrer' }))
  await user.click(within(screen.getByRole('dialog', { name: 'Trier et filtrer' })).getByRole('button', { name: 'Rafraîchir' }))
  // Le parent recharge les projets et les partages (reloadKey) ; la liste suit.
  expect(onChanged).toHaveBeenCalledTimes(1)
})

it('l’en-tête du projet donne son nom, son nombre de réunions et avec qui il est partagé', async () => {
  render(<LibraryPanel reloadKey={0} viewScope="climate-id" projects={projects}
                       titre="Climat" partageAvec={['carole', 'bruno']} onSelectProject={vi.fn()} />)
  expect(await screen.findByRole('button', { name: 'Climat' })).toBeInTheDocument()
  expect(screen.getByText(/avec carole, bruno/i)).toBeInTheDocument()
})

it('propose Partager au propriétaire d’un projet sans partages', async () => {
  const user = userEvent.setup()
  const onPartager = vi.fn()
  render(<LibraryPanel reloadKey={0} viewScope="climate-id" projects={projects}
                       titre="Climat" partageAvec={[]} onPartager={onPartager} />)
  await user.click(screen.getByRole('button', { name: 'Partager' }))
  expect(onPartager).toHaveBeenCalledTimes(1)
})

it('sans droit de partager (réception, lecture seule), l’en-tête n’offre pas Partager', async () => {
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} titre="Non classé" />)
  await screen.findByRole('heading', { name: 'Réunions' })
  expect(screen.queryByRole('button', { name: 'Partager' })).not.toBeInTheDocument()
  expect(screen.queryByText(/partagé avec/i)).not.toBeInTheDocument()
})

it('le menu Projets ramène de Climat à « Tous mes projets »', async () => {
  const user = userEvent.setup()
  const onSelectProject = vi.fn()
  render(<LibraryPanel reloadKey={0} viewScope="climate-id" projects={projects} titre="Climat"
                       onSelectProject={onSelectProject} />)
  await user.click(await screen.findByRole('button', { name: 'Climat' }))
  const menu = screen.getByRole('dialog', { name: 'Projets' })
  await user.click(within(menu).getByRole('link', { name: /Tous mes projets/ }))
  expect(onSelectProject).toHaveBeenCalledWith('all')
})

it('ouverte depuis « Tous mes projets », une réunion montre SON projet dans le fil d’Ariane', async () => {
  const user = userEvent.setup()
  const onSelectProject = vi.fn()
  const onMeetingChanged = vi.fn()
  render(<AudioProvider><LibraryPanel reloadKey={0} viewScope="all" projects={projects}
                       openMeetingId="meeting-id" onMeetingChanged={onMeetingChanged}
                       onSelectProject={onSelectProject} /></AudioProvider>)
  // La liste charge d'abord ; le fil de la réunion n'arrive qu'avec elle.
  const lien = await screen.findByRole('link', { name: 'Non classé' })
  expect(within(screen.getByRole('navigation', { name: /fil d.ariane/i })).getByText('Réunion test')).toBeInTheDocument()
  // Le projet du fil consulte CE projet, et referme la réunion.
  await user.click(lien)
  expect(onSelectProject).toHaveBeenCalledWith('project-id')
  expect(onMeetingChanged).toHaveBeenCalledWith(null)
})

it('le fil d’Ariane garde le niveau « projet » pour une réunion d’un projet reçu', async () => {
  const recue: Meeting = { ...meeting, project_id: 'recu-id', project: 'Équipe partenaire' }
  recue.transcripts = [{ ...transcript, project_id: 'recu-id', project: 'Équipe partenaire' }]
  recue.preferred_transcript = recue.transcripts[0]
  vi.mocked(getMeetings).mockResolvedValue([recue])
  render(<AudioProvider><LibraryPanel reloadKey={0} viewScope="shared" projects={projects}
                       openMeetingId="meeting-id" onSelectProject={vi.fn()} /></AudioProvider>)
  expect(await screen.findByRole('link', { name: 'Équipe partenaire' })).toBeInTheDocument()
})

it('les flèches vont à la réunion voisine du MÊME projet', async () => {
  const user = userEvent.setup()
  const autre: Meeting = { ...meeting, id: 'm2', title: 'Deuxième', date: '2026-07-25',
    transcripts: [{ ...transcript, name: 'm2.md', id: 'd2', meeting_id: 'm2', title: 'Deuxième', date: '2026-07-25' }],
    reports: [], preferred_transcript: { ...transcript, name: 'm2.md', id: 'd2', meeting_id: 'm2', title: 'Deuxième', date: '2026-07-25' } }
  const ailleurs: Meeting = { ...meeting, id: 'm3', title: 'Ailleurs', project_id: 'climate-id', project: 'Climat', date: '2026-07-23',
    transcripts: [{ ...transcript, name: 'm3.md', id: 'd3', meeting_id: 'm3', project_id: 'climate-id', title: 'Ailleurs', date: '2026-07-23' }],
    reports: [], preferred_transcript: { ...transcript, name: 'm3.md', id: 'd3', meeting_id: 'm3', project_id: 'climate-id', title: 'Ailleurs', date: '2026-07-23' } }
  vi.mocked(getMeetings).mockResolvedValue([meeting, ailleurs, autre])
  const onMeetingChanged = vi.fn()
  render(<AudioProvider><LibraryPanel reloadKey={0} viewScope="all" projects={projects}
                       openMeetingId="meeting-id" onMeetingChanged={onMeetingChanged} /></AudioProvider>)
  const suivante = await screen.findByRole('button', { name: 'Réunion suivante' })
  expect(screen.getByRole('button', { name: 'Réunion précédente' })).toBeDisabled()
  await user.click(suivante)
  // « Ailleurs » (autre projet, entre les deux dates) est sautée.
  expect(onMeetingChanged).toHaveBeenLastCalledWith('m2')
})


it('la colonne « projet » de la liste n’apparaît que quand plusieurs projets sont affichés', async () => {
  const { unmount } = render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)
  await screen.findByText('21/07/2026')
  expect(document.querySelector('.meeting-project')).toBeNull()
  unmount()
  render(<LibraryPanel reloadKey={0} viewScope="all" projects={projects} />)
  await screen.findByText('21/07/2026')
  expect(document.querySelector('.meeting-project')).not.toBeNull()
})

it('dans une réunion ouverte par la Bibliothèque, le fil d’Ariane remplace le bouton « Bibliothèque »', async () => {
  render(<AudioProvider><LibraryPanel reloadKey={0} viewScope="project-id" projects={projects}
                       openMeetingId="meeting-id" onSelectProject={vi.fn()} /></AudioProvider>)
  await screen.findByRole('navigation', { name: /fil d.ariane/i })
  await screen.findByRole('link', { name: 'Non classé' })
  expect(screen.queryByRole('button', { name: /^← ?Bibliothèque$|^Bibliothèque$/ })).not.toBeInTheDocument()
})


const PHRASE_ECHEC = 'Les réunions n’ont pas pu être chargées.'
const ECHEC_SERVEUR = new Error('HTTP 503: {"detail":"base indisponible"}')

/** Une promesse qu'on résout ou qu'on rejette à la main, pour tenir un chargement « en cours ». */
function enAttente<T>() {
  let resoudre!: (v: T) => void
  let rejeter!: (e: unknown) => void
  const promesse = new Promise<T>((ok, ko) => { resoudre = ok; rejeter = ko })
  return { promesse, resoudre, rejeter }
}


it('un chargement qui échoue le dit et propose « Réessayer » : ni « Aucune réunion » ni l’invitation à transcrire', async () => {
  vi.mocked(getMeetings).mockRejectedValue(ECHEC_SERVEUR)
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} onTranscrire={vi.fn()} />)

  expect(await screen.findByRole('alert')).toHaveTextContent(PHRASE_ECHEC)
  expect(screen.getByRole('button', { name: 'Réessayer' })).toBeInTheDocument()
  expect(screen.queryByText('Aucune réunion')).toBeNull()
  expect(screen.queryByRole('button', { name: 'Transcrire un enregistrement' })).toBeNull()
  // Le texte de l'exception n'est jamais montré.
  expect(document.body.textContent).not.toMatch(/HTTP|base indisponible/)
})


it('témoin : une bibliothèque réellement vide dit « Aucune réunion », sans alerte', async () => {
  vi.mocked(getMeetings).mockResolvedValue([])
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} onTranscrire={vi.fn()} />)

  expect(await screen.findByText('Aucune réunion')).toBeInTheDocument()
  expect(screen.queryByRole('alert')).toBeNull()
})


it('« Réessayer » repasse par l’attente, efface l’échec et affiche la liste quand le chargement réussit', async () => {
  const user = userEvent.setup()
  const seconde = enAttente<Meeting[]>()
  vi.mocked(getMeetings).mockRejectedValueOnce(ECHEC_SERVEUR).mockReturnValueOnce(seconde.promesse)
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)

  await user.click(await screen.findByRole('button', { name: 'Réessayer' }))
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.getByLabelText('Chargement des réunions')).toBeInTheDocument()

  seconde.resoudre([meeting])
  expect(await screen.findByText('21/07/2026')).toBeInTheDocument()
  expect(screen.queryByRole('alert')).toBeNull()
})


it('un second échec qui suit le « Réessayer » de la personne redonne le focus au bouton', async () => {
  const user = userEvent.setup()
  vi.mocked(getMeetings).mockRejectedValue(ECHEC_SERVEUR)
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)

  await user.click(await screen.findByRole('button', { name: 'Réessayer' }))
  await waitFor(() => expect(getMeetings).toHaveBeenCalledTimes(2))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Réessayer' })).toHaveFocus())
})


it('un échec qui suit une liste déjà affichée remplace cette liste (elle ne correspond plus à la requête)', async () => {
  const { rerender } = render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)
  expect(await screen.findByText('21/07/2026')).toBeInTheDocument()

  vi.mocked(getMeetings).mockRejectedValueOnce(ECHEC_SERVEUR)
  rerender(<LibraryPanel reloadKey={1} viewScope="project-id" projects={projects} />)

  expect(await screen.findByRole('alert')).toHaveTextContent(PHRASE_ECHEC)
  expect(screen.queryByText('21/07/2026')).toBeNull()
})


it('l’échec d’un chargement périmé (la portée a changé entre-temps) ne remplace pas la réponse la plus récente', async () => {
  const ancien = enAttente<Meeting[]>()
  vi.mocked(getMeetings).mockReturnValueOnce(ancien.promesse).mockResolvedValueOnce([meeting])
  const { rerender } = render(<LibraryPanel reloadKey={0} viewScope="projet-a" projects={projects} />)
  rerender(<LibraryPanel reloadKey={0} viewScope="projet-b" projects={projects} />)

  expect(await screen.findByText('21/07/2026')).toBeInTheDocument()
  ancien.rejeter(ECHEC_SERVEUR)
  await new Promise((fin) => setTimeout(fin, 20))
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.getByText('21/07/2026')).toBeInTheDocument()
})


it('l’échec d’une ACTION (déplacer) garde la liste : seul le chargement remplace la liste par l’état d’échec', async () => {
  const user = userEvent.setup()
  vi.mocked(moveMeeting).mockRejectedValue(new Error('refus du déplacement'))
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)

  await user.click(await screen.findByRole('button', { name: translate('fr', 'library.actions.aria', { titre: 'Réunion test' }) }))
  await user.selectOptions(screen.getByRole('combobox', { name: translate('fr', 'library.menu.classify.aria', { titre: 'Réunion test' }) }), 'climate-id')

  await waitFor(() => expect(moveMeeting).toHaveBeenCalled())
  expect(screen.getByText('21/07/2026')).toBeInTheDocument()
  // La liste reste ; l'état d'échec du chargement (avec « Réessayer ») n'apparaît pas. La phrase de l'action, elle, s'annonce.
  expect(screen.queryByRole('button', { name: 'Réessayer' })).toBeNull()
  expect(await screen.findByRole('alert')).toHaveTextContent('Le déplacement n’a pas abouti.')
})


it('en anglais, la phrase d’échec et l’action de reprise sont en anglais', async () => {
  vi.mocked(getMeetings).mockRejectedValue(ECHEC_SERVEUR)
  render(
    <LangProvider initiale="en">
      <LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />
    </LangProvider>,
  )

  expect(await screen.findByRole('alert')).toHaveTextContent('Meetings could not be loaded.')
  expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
})


it('pendant un échec de chargement, le sous-titre n’affirme aucun nombre de réunions ; après un succès il le dit', async () => {
  const user = userEvent.setup()
  vi.mocked(getMeetings).mockRejectedValueOnce(ECHEC_SERVEUR)
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)

  await screen.findByRole('alert')
  expect(screen.queryByText(/^\d+ réunions?$/)).toBeNull()

  await user.click(screen.getByRole('button', { name: 'Réessayer' }))
  expect(await screen.findByText('1 réunion')).toBeInTheDocument()
})


it('avant la première réponse, le sous-titre n’affirme aucun nombre de réunions ; il le dit ensuite', async () => {
  const premiere = enAttente<Meeting[]>()
  vi.mocked(getMeetings).mockReturnValueOnce(premiere.promesse)
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)

  expect(screen.getByLabelText('Chargement des réunions')).toBeInTheDocument()
  expect(screen.queryByText(/^\d+ réunions?$/)).toBeNull()

  await act(async () => { premiere.resoudre([meeting]) })
  expect(await screen.findByText('1 réunion')).toBeInTheDocument()
})


it('en anglais, la date d’une réunion de la liste se lit « 21 Jul 2026 », jamais « 21/07/2026 »', async () => {
  render(
    <LangProvider initiale="en">
      <LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />
    </LangProvider>,
  )

  expect(await screen.findByText('21 Jul 2026')).toBeInTheDocument()
  expect(screen.queryByText('21/07/2026')).toBeNull()
})

it.each(['fr', 'en'] as const)('affiche l’année dans la colonne date uniquement hors de l’année en cours (%s)', async (langue) => {
  const annee = new Date().getFullYear()
  vi.mocked(getMeetings).mockResolvedValue([
    { ...meeting, date: `${annee}-07-21` },
    { ...meeting, id: 'ancienne', title: 'Archives', date: `${annee - 1}-07-21` },
  ])
  render(<LangProvider initiale={langue}><LibraryPanel reloadKey={0} viewScope="project-id" /></LangProvider>)

  const liste = await screen.findAllByRole('link')
  const lireDate = (titre: string) => liste.find((lien) => lien.textContent === titre)?.closest('li')?.querySelector('time')
  expect(lireDate('Réunion test')).toHaveTextContent(langue === 'fr' ? /^21juil\.$/ : /^21Jul$/)
  expect(lireDate('Archives')).toHaveTextContent(String(annee - 1))
})


it('l’échec d’un déplacement dit la phrase du contexte : ni « HTTP », ni le texte de l’exception', async () => {
  const user = userEvent.setup()
  vi.mocked(moveMeeting).mockRejectedValue(new Error('HTTP 500: {"detail":"refus-brut-du-deplacement"}'))
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)

  await user.click(await screen.findByRole('button', { name: translate('fr', 'library.actions.aria', { titre: 'Réunion test' }) }))
  await user.selectOptions(screen.getByRole('combobox', { name: translate('fr', 'library.menu.classify.aria', { titre: 'Réunion test' }) }), 'climate-id')

  expect(await screen.findByText('Le déplacement n’a pas abouti.')).toBeInTheDocument()
  expect(document.body.textContent).not.toMatch(/HTTP|refus-brut/)
})


it('un conflit de déplacement dit la phrase du catalogue, jamais celle du serveur', async () => {
  const user = userEvent.setup()
  vi.mocked(moveMeeting).mockRejectedValue(new ErreurAvecCode('meeting.move.conflict', 'Réunion introuvable ou conflit dans la destination'))
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)

  await user.click(await screen.findByRole('button', { name: translate('fr', 'library.actions.aria', { titre: 'Réunion test' }) }))
  await user.selectOptions(screen.getByRole('combobox', { name: translate('fr', 'library.menu.classify.aria', { titre: 'Réunion test' }) }), 'climate-id')

  expect(await screen.findByText(/un document de même nom existe peut-être déjà dans le projet de destination/)).toBeInTheDocument()
  expect(document.body.textContent).not.toMatch(/introuvable ou conflit/)
})


it('l’échec d’un archivage dit la phrase du contexte : ni « HTTP », ni le texte de l’exception', async () => {
  const user = userEvent.setup()
  vi.mocked(archiveMeeting).mockRejectedValue(new Error('HTTP 500: {"detail":"archivage-brut"}'))
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />, { wrapper: avecConfirmation })

  await user.click(await screen.findByRole('button', { name: translate('fr', 'library.actions.aria', { titre: 'Réunion test' }) }))
  await user.click(screen.getByRole('button', { name: /Archiver/ }))
  await confirmerLaFenetre(user)

  expect(await screen.findByText('L’archivage n’a pas abouti entièrement.')).toBeInTheDocument()
  expect(document.body.textContent).not.toMatch(/HTTP|archivage-brut/)
})


it('archiver une réunion demande confirmation dans la fenêtre de l’application ; un refus n’archive rien', async () => {
  const user = userEvent.setup()
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />, { wrapper: avecConfirmation })

  await user.click(await screen.findByRole('button', { name: translate('fr', 'library.actions.aria', { titre: 'Réunion test' }) }))
  await user.click(screen.getByRole('button', { name: /Archiver/ }))

  expect(await fenetreDeConfirmation()).toHaveAccessibleName(translate('fr', 'library.archiveMeeting.titre', { titre: 'Réunion test' }))
  expect(await phraseDeLaFenetre()).toBe('Tous ses transcripts et comptes rendus seront déplacés dans la corbeille. Cette action reste réversible.')
  expect(within(await fenetreDeConfirmation()).getByRole('button', { name: 'Archiver la réunion' })).toBeInTheDocument()
  await refuser(user)

  aucuneFenetreDeConfirmation()
  expect(archiveMeeting).not.toHaveBeenCalled()
})


it('l’échec d’un archivage reste affiché quand la liste se recharge ensuite, sans texte brut', async () => {
  const user = userEvent.setup()
  vi.mocked(archiveMeeting).mockRejectedValue(new Error('HTTP 500: {"detail":"archivage-brut"}'))
  const monter = (cle: number) => (
    <LibraryPanel reloadKey={cle} viewScope="project-id" projects={projects} onChanged={() => rendu.rerender(monter(cle + 1))} />)
  const rendu = render(monter(0), { wrapper: avecConfirmation })

  await user.click(await screen.findByRole('button', { name: translate('fr', 'library.actions.aria', { titre: 'Réunion test' }) }))
  await user.click(screen.getByRole('button', { name: /Archiver/ }))
  await confirmerLaFenetre(user)

  expect(await screen.findByRole('alert')).toHaveTextContent('L’archivage n’a pas abouti entièrement.')
  await waitFor(() => expect(vi.mocked(getMeetings).mock.calls.length).toBeGreaterThanOrEqual(2))   // la liste a bien été rechargée
  expect(screen.getByRole('alert')).toHaveTextContent('L’archivage n’a pas abouti entièrement.')
  expect(document.body.textContent).not.toMatch(/HTTP|archivage-brut/)
})


it('l’écran a un seul titre de niveau 1 : son périmètre', async () => {
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)

  expect(await screen.findByRole('heading', { level: 1, name: 'Réunions' })).toBeInTheDocument()
  expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
})


it('le tri expose un groupe radio nommé et les filtres exposent leur état', async () => {
  const user = userEvent.setup()
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)
  await screen.findByRole('button', { name: translate('fr', 'library.actions.aria', { titre: 'Réunion test' }) })

  await user.click(screen.getByRole('button', { name: 'Trier et filtrer' }))
  const groupe = screen.getByRole('radiogroup', { name: 'Trier' })
  const tris = within(groupe).getAllByRole('radio')
  expect(tris).toHaveLength(4)
  expect(within(groupe).getByRole('radio', { name: 'Plus récentes', checked: true })).toBeVisible()
  await user.click(within(groupe).getByRole('radio', { name: 'Plus anciennes' }))
  expect(within(groupe).getByRole('radio', { name: 'Plus anciennes', checked: true })).toBeVisible()
  await user.keyboard('{Escape}')

  const filtres = screen.getByRole('group', { name: 'Présence d’un compte rendu' })
  const filtre = within(filtres).getByRole('button', { name: 'Sans compte rendu' })
  expect(filtre).toHaveAttribute('aria-pressed', 'false')
  await user.click(filtre)
  expect(filtre).toHaveAttribute('aria-pressed', 'true')
})


it('décrit la date, la durée et les voix sur le lien de la réunion, sans imbriquer les commandes', async () => {
  render(<LibraryPanel reloadKey={0} viewScope="project-id" projects={projects} />)
  const lien = await screen.findByRole('link', { name: /^Ouvrir la réunion/ })
  expect(lien).toHaveAccessibleDescription(/Date de la réunion 21\/07\/2026 Durée 10 min 2 voix/)
  expect(lien.querySelector('button')).toBeNull()
  expect(lien).toHaveAttribute('href', '?vue=library&projet=project-id&reunion=meeting-id')
})

it('départage deux réunions du même jour par generated_at, malgré la dernière modification', async () => {
  vi.mocked(getMeetings).mockResolvedValue([
    { ...meeting, id: 'a', title: 'Régénérée après coup', generated_at: '2026-07-21T09:30:00+02:00', modified: 90 },
    { ...meeting, id: 'b', title: 'Transcrite plus tard', generated_at: '2026-07-21T08:30:00Z', modified: 5 },
  ])
  render(<LibraryPanel reloadKey={0} viewScope="project-id" />)
  await ligneDe('Transcrite plus tard')
  expect(getMeetings).toHaveBeenLastCalledWith(expect.objectContaining({ sort: 'date', order: 'desc' }))
  expect(screen.getAllByRole('link', { name: /^Ouvrir la réunion/ }).map((lien) => lien.textContent))
    .toEqual(['Transcrite plus tard', 'Régénérée après coup'])
})

it('nomme la section des réunions en cours épinglées avant les réunions récentes', async () => {
  vi.mocked(getMeetings).mockResolvedValue([
    { ...meeting, id: 'recente', title: 'Réunion récente', date: '2026-12-10' },
    { ...aRelancer, title: 'Réunion ancienne', date: '2025-12-06' },
  ])
  render(ecranVoix([{ ...suiviVoix, statut: 'running', etat_file: 'en_cours', en_attente: false }], false))

  const active = await ligneDe('Réunion ancienne')
  const surtitre = screen.getByRole('heading', { name: 'En cours' })
  expect(surtitre.closest('li')?.nextElementSibling).toBe(active)
  expect(screen.getAllByRole('link', { name: /^Ouvrir la réunion/ }).map((lien) => lien.textContent))
    .toEqual(['Réunion ancienne', 'Réunion récente'])
})

it('filtre par titre affiché, annonce le décompte et permet de retirer le filtre', async () => {
  const user = userEvent.setup()
  vi.mocked(getMeetings).mockResolvedValue([
    { ...meeting, title: 'Équipe Budget' },
    { ...aRelancer, id: 'b', title: 'Autre réunion', source: 'budget.mp3' },
  ])
  render(<LibraryPanel reloadKey={0} viewScope="project-id" />)
  await ligneDe('Autre réunion')
  const declencheur = screen.getByRole('button', { name: 'Trier et filtrer' })
  declencheur.focus()
  await user.keyboard('{Enter}')
  const dialogue = screen.getByRole('dialog', { name: 'Trier et filtrer' })
  expect(within(dialogue).queryByRole('radiogroup', { name: 'Langue' })).not.toBeInTheDocument()
  await user.type(within(dialogue).getByRole('searchbox'), 'equipe')
  await user.keyboard('{Escape}')
  expect(declencheur).toHaveFocus()
  expect(declencheur).toHaveAttribute('aria-expanded', 'false')
  expect(await ligneDe('Équipe Budget')).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: /Autre réunion/ })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Avec compte rendu' })).toHaveAccessibleDescription('1 réunion')
  await user.click(screen.getByRole('button', { name: translate('fr', 'library.filter.remove', { filtre: translate('fr', 'text.quote', { texte: 'equipe' }) }) }))
  expect(await ligneDe('Autre réunion')).toBeInTheDocument()
})

it.each([
  { lang: 'fr', menu: 'Trier et filtrer', groupe: 'Langue', anglais: 'Anglais', francais: 'Français', effacer: 'Effacer le filtre par titre' },
  { lang: 'en', menu: 'Sort and filter', groupe: 'Language', anglais: 'English', francais: 'French', effacer: 'Clear the title filter' },
] as const)('affiche les noms de langue et efface le titre en gardant le focus ($lang)', async ({
  lang, menu, groupe, anglais, francais, effacer,
}) => {
  const user = userEvent.setup()
  vi.mocked(getLanguages).mockResolvedValue(['en', 'fr'])
  vi.mocked(getMeetings).mockResolvedValue([
    meeting, { ...meeting, id: 'english', title: 'Planning', language: 'en' },
  ])
  render(<LangProvider initiale={lang}><LibraryPanel reloadKey={0} viewScope="project-id" /></LangProvider>)

  await user.click(screen.getByRole('button', { name: menu }))
  const dialogue = screen.getByRole('dialog', { name: menu })
  const langues = within(dialogue).getByRole('radiogroup', { name: groupe })
  expect(within(langues).getByRole('radio', { name: anglais })).toBeVisible()
  await user.click(within(langues).getByRole('radio', { name: francais }))
  expect(screen.queryByRole('link', { name: /Planning/ })).not.toBeInTheDocument()

  const champ = within(dialogue).getByRole('searchbox')
  await user.type(champ, 'budget')
  expect(screen.queryByRole('link', { name: /Réunion test/ })).not.toBeInTheDocument()
  await user.click(within(dialogue).getByRole('button', { name: effacer }))
  expect(champ).toHaveValue('')
  expect(champ).toHaveFocus()
  expect(screen.getByRole('link', { name: /Réunion test/ })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: /Planning/ })).not.toBeInTheDocument()
})

it('change le type du projet sans régénérer et compte chaque réunion rédigée une fois', async () => {
  const user = userEvent.setup()
  const surChangerType = vi.fn().mockResolvedValue(undefined)
  vi.mocked(lancerCompteRendu).mockClear()
  vi.mocked(getMeetings).mockResolvedValue([{
    ...meeting, reports: [report, { ...report, name: 'meeting-cr-2.md', id: 'report-2' }],
  }])
  render(<LibraryPanel reloadKey={0} viewScope="project-id" titre="Climat"
                       typeProjet="projet" surChangerType={surChangerType} />)
  await ligneDe('Réunion test')
  const badge = screen.getByRole('button', { name: /Type de réunion : Réunion de projet/ })
  await user.click(badge)
  const dialogue = within(screen.getByRole('dialog', { name: 'Type de réunion' }))
  const appliquer = dialogue.getByRole('button', { name: 'Appliquer' })
  expect(dialogue.getAllByRole('radio')).toHaveLength(10)
  expect(dialogue.getByRole('radio', { name: 'Réunion de projet' })).toBeChecked()
  expect(appliquer).toBeDisabled()
  await user.click(dialogue.getByRole('radio', { name: 'Comité de pilotage' }))
  expect(dialogue.getByText('actuel')).toBeVisible()
  expect(dialogue.getByText(translate('fr', 'project.type.existing.one'), { collapseWhitespace: false })).toBeVisible()
  await user.click(appliquer)
  expect(surChangerType).toHaveBeenCalledExactlyOnceWith('steerco')
  expect(await screen.findByText('Type changé : Comité de pilotage.')).toBeVisible()
  expect(screen.getByText(translate('fr', 'project.type.notice.one'), { collapseWhitespace: false })).toBeVisible()
  expect(screen.queryByRole('dialog', { name: 'Type de réunion' })).not.toBeInTheDocument()
  expect(badge).toHaveFocus()
  expect(lancerCompteRendu).not.toHaveBeenCalled()
})

it('montre le type d’un projet reçu sans commande de modification', () => {
  render(
    <PartageContext.Provider value={{ lectureSeule: true, peutPartager: () => false }}>
      <LibraryPanel reloadKey={0} viewScope="project-id" titre="Climat" proprietaire="Zoé" typeProjet="steerco" />
    </PartageContext.Provider>,
  )
  const badge = screen.getByTitle('Type de réunion, choisi par le propriétaire')
  expect(badge).toHaveTextContent('Comité de pilotage')
  expect(badge.closest('button')).toBeNull()
})

it('compare uniquement le type déclaré dans la provenance du rapport ouvert depuis la liste', async () => {
  const user = userEvent.setup()
  const Projet = { id: 'project-id', name: 'Climat', project: 'Climat', kind: 'regular' as const, count: 1, genre: 'steerco' }
  vi.mocked(getTranscript).mockResolvedValue({
    name: report.name, meta: { type: 'report', genre: 'webinar', pipeline: { template: { genre: 'projet' } } },
    body: '# Compte rendu', content: '# Compte rendu',
  })
  render(<LibraryPanel reloadKey={0} viewScope={Projet.id} projects={[Projet]} />)
  await user.click(within(await ligneDe('Réunion test')).getByRole('button', { name: 'Régénérer' }))
  const comparaison = translate('fr', 'project.type.regenerate', {
    ancien: 'Réunion de projet', type: 'Comité de pilotage',
  })
  expect(await screen.findByText(comparaison, { collapseWhitespace: false })).toBeVisible()
  expect(getTranscript).toHaveBeenCalledWith(report.name, expect.any(String))
  await user.click(screen.getByRole('button', { name: 'Fermer' }))
  vi.mocked(getTranscript).mockResolvedValue({
    name: report.name, meta: { type: 'report', genre: 'projet' }, body: '# Compte rendu', content: '# Compte rendu',
  })
  await user.click(within(await ligneDe('Réunion test')).getByRole('button', { name: 'Régénérer' }))
  await screen.findByRole('radio', { name: /^(En local|Local)$/ })
  expect(screen.queryByText(/Le compte rendu actuel suit/)).not.toBeInTheDocument()
})
