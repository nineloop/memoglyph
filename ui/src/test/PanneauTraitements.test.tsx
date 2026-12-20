import { translate } from '../lib/i18n'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentProps } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { AnnulationError } from '../api'
import type { ListeTraitements, Traitement } from '../api'
import { IndicateurTraitements } from '../components/IndicateurTraitements'
import { LangProvider } from '../components/LangProvider'
import { PanneauTraitements } from '../components/PanneauTraitements'
import { SessionContext } from '../lib/sessionContext'
import { aucuneFenetreDeConfirmation, avecConfirmation, confirmer as confirmerLaFenetre, fenetreDeConfirmation, phraseDeLaFenetre, refuser } from './confirmation'

const T = (extra: Partial<Traitement> = {}): Traitement => ({
  id: 'j1', nature: 'transcription', statut: 'running', en_attente: false, progression: 0.4,
  titre: 'visio du 2 novembre', projet_id: 'P', projet_nom: 'Réunions AMI', etape: 2, etapes: 5,
  message_code: null, message_params: {}, debut: 1000, meeting: null,
  erreur: null, erreur_code: null, erreur_params: {}, ...extra,
})
const L = (traitements: Traitement[], actifs = 0, attente = 0): ListeTraitements =>
  ({ traitements, actifs, en_attente: attente })
const MAINTENANT = 1000 + 4 * 60 + 10

beforeEach(() => { localStorage.clear(); localStorage.setItem('memoglyph.lang', 'fr') })

describe('l\'indicateur de la barre haute', () => {
  it('est caché quand rien ne tourne', () => {
    const { container } = render(<LangProvider><IndicateurTraitements liste={L([], 0, 0)} ouvert={false} surBasculer={() => {}} /></LangProvider>)
    expect(container).toBeEmptyDOMElement()
    const { container: c2 } = render(<LangProvider><IndicateurTraitements liste={null} ouvert={false} surBasculer={() => {}} /></LangProvider>)
    expect(c2).toBeEmptyDOMElement()
  })

  it('tant que la liste est inconnue, le texte et le nom accessible n’affirment aucun zéro ; un zéro réel reste un zéro', () => {
    const inconnue = render(<LangProvider><IndicateurTraitements liste={null} ouvert surBasculer={() => {}} /></LangProvider>)
    const bouton = screen.getByRole('button', { name: 'Traitements' })
    expect(bouton).toHaveTextContent('Traitements')
    expect(bouton).not.toHaveTextContent('0')
    expect(bouton).not.toHaveAccessibleName(/0 en cours/)
    inconnue.unmount()

    render(<LangProvider><IndicateurTraitements liste={L([], 0, 0)} ouvert surBasculer={() => {}} /></LangProvider>)
    expect(screen.getByRole('button')).toHaveAccessibleName(/0 en cours, 0 en attente/)
  })

  it('porte les comptes dans son nom accessible et dans son texte', () => {
    render(<LangProvider><IndicateurTraitements liste={L([T()], 1, 2)} ouvert={false} surBasculer={() => {}} /></LangProvider>)
    const bouton = screen.getByRole('button', { name: /traitements : 1 en cours, 2 en attente/i })
    expect(bouton).toHaveAttribute('aria-expanded', 'false')
    expect(bouton).toHaveTextContent('1 en cours')
    expect(bouton).toHaveTextContent('2 en attente')
  })

  it('garde les deux états visibles dans la bande mobile', () => {
    render(<LangProvider><IndicateurTraitements liste={L([T()], 1, 2)} ouvert={false} surBasculer={() => {}} /></LangProvider>)
    expect(screen.getByRole('button')).toHaveTextContent('1 en cours · 2 en attente')
  })

  it('un clic ouvre ou ferme le panneau', async () => {
    const basculer = vi.fn()
    render(<LangProvider><IndicateurTraitements liste={L([T()], 1, 0)} ouvert={false} surBasculer={basculer} /></LangProvider>)
    await userEvent.click(screen.getByRole('button', { name: /traitements/i }))
    expect(basculer).toHaveBeenCalledTimes(1)
  })

  it('permet d’ouvrir Traitements après une capture terminée avec repli, file vide', async () => {
    const basculer = vi.fn()
    render(<LangProvider><IndicateurTraitements liste={L([T({ statut: 'done', repli_mistral: true, debut: Date.now() / 1000 })])}
                                              ouvert={false} surBasculer={basculer} /></LangProvider>)
    await userEvent.click(screen.getByRole('button', { name: 'Traitements' }))
    expect(basculer).toHaveBeenCalledOnce()
  })

  it('expire 24 h après le début du dernier repli, sans attendre la prochaine relève', () => {
    vi.useFakeTimers()
    try {
      const debut = Date.now() / 1000 - 24 * 60 * 60 + 1
      render(<LangProvider><IndicateurTraitements liste={L([
        T({ id: 'ancien', statut: 'done', repli_mistral: true, debut: debut - 60 }),
        T({ id: 'dernier', statut: 'done', repli_mistral: true, debut }),
      ])} ouvert={false} surBasculer={() => {}} /></LangProvider>)
      act(() => vi.advanceTimersByTime(999))
      expect(screen.getByRole('button', { name: 'Traitements' })).toBeVisible()
      act(() => vi.advanceTimersByTime(1))
      expect(screen.queryByRole('button', { name: 'Traitements' })).not.toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it('anime le signal uniquement avec un traitement en cours', () => {
    const { container, rerender } = render(<LangProvider><IndicateurTraitements liste={L([T()], 1, 0)}
                                               ouvert={false} surBasculer={() => {}} /></LangProvider>)
    expect(container.querySelector('.indicateur-rotation')).toBeInTheDocument()
    rerender(<LangProvider><IndicateurTraitements liste={L([T({ statut: 'pending', en_attente: true })], 0, 1)}
                                                 ouvert={false} surBasculer={() => {}} /></LangProvider>)
    expect(container.querySelector('.indicateur-signal .icon')).not.toHaveClass('indicateur-rotation')
  })

  it('reste affiché tant que le panneau est ouvert, même quand tout est fini', () => {
    render(<LangProvider><IndicateurTraitements liste={L([T({ statut: 'done' })], 0, 0)} ouvert surBasculer={() => {}} /></LangProvider>)
    expect(screen.getByRole('button', { name: /traitements/i })).toHaveAttribute('aria-expanded', 'true')
  })
})

describe('le panneau des traitements', () => {
  const monter = (liste: ListeTraitements | null, props: Partial<React.ComponentProps<typeof PanneauTraitements>> = {}) => {
    const surFermer = vi.fn(), surOuvrir = vi.fn()
    render(<LangProvider><PanneauTraitements liste={liste} maintenant={MAINTENANT} surFermer={surFermer}
                                             surOuvrirReunion={surOuvrir} {...props} /></LangProvider>)
    return { surFermer, surOuvrir }
  }

  it('montre un traitement en cours : état avec libellé, titre, projet · étape n sur N · durée, progression', () => {
    monter(L([T()], 1, 0))
    const item = screen.getByRole('listitem')
    expect(within(item).getByText('En cours')).toBeInTheDocument()          // un libellé, pas seulement une couleur
    expect(within(item).getByText('visio du 2 novembre')).toBeInTheDocument()
    expect(item).toHaveTextContent('Réunions AMI')
    expect(item).toHaveTextContent('étape 2 sur 5')
    expect(item).toHaveTextContent('depuis 4 min')                 // en cours : « depuis »
    const barre = within(item).getByRole('progressbar')
    expect(barre).toHaveAttribute('aria-valuenow', '40')
    expect(barre).toHaveAccessibleName(/progression : 40 %/i)
  })

  it('un traitement en attente le dit, sans étape ni progression trompeuses', () => {
    monter(L([T({ statut: 'pending', en_attente: true, etape: null, progression: 0 })], 0, 1))
    const item = screen.getByRole('listitem')
    expect(within(item).getByText('En attente')).toBeInTheDocument()
    expect(item).toHaveTextContent(/un autre traitement est en cours/i)
    expect(within(item).queryByRole('progressbar')).not.toBeInTheDocument()
  })

  it('place une interruption en tête et relance le job sur un clic', async () => {
    const fetch = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{}'))
    try {
      monter(L([T({ id: 'suivant' }), T({ id: 'interrompu', statut: 'error', etat_file: 'a_reprendre',
        etape_arret: 'locuteurs', etapes_faites: ['transcription'], titre: 'Point préparation' })]))
      const interruption = screen.getAllByRole('listitem')[0]
      expect(interruption).toHaveTextContent('Fait : Transcription.')
      expect(interruption).toHaveTextContent('Arrêté à l’étape « Voix ».')
      expect(fetch).not.toHaveBeenCalled()
      await userEvent.click(within(interruption).getByRole('button', { name: 'Relancer' }))
      expect(fetch).toHaveBeenCalledWith('/api/jobs/interrompu/restart', expect.objectContaining({ method: 'POST' }))
    } finally {
      fetch.mockRestore()
    }
  })

  it('nomme la tâche qui occupe le créneau', () => {
    monter(L([T({ en_attente: true, en_attente_de: 'rapport' })], 0, 1))
    expect(screen.getByText('En attente d’un compte rendu.')).toBeInTheDocument()
  })

  it('un traitement terminé dit « il y a 2 min » (comme l\'anglais « 2 min ago »), pas « depuis »', () => {
    monter(L([T({ statut: 'done', progression: 1, debut: 1000 + 4 * 60 + 10 - 2 * 60 })]))
    const item = screen.getByRole('listitem')
    expect(item).toHaveTextContent('il y a 2 min')
    expect(item).not.toHaveTextContent('depuis')
  })

  it.each([
    ['fr', 'Mistral a refusé la demande (crédits absents ou épuisés). La transcription a été faite sur le Mac.'],
    ['en', 'Mistral declined the request (credits unavailable or exhausted). The transcription was done on the Mac.'],
  ])('annonce le repli de la transcription terminée en %s', (langue, phrase) => {
    localStorage.setItem('memoglyph.lang', langue)
    monter(L([
      T({ id: 'repli', statut: 'done', repli_mistral: true }),
      T({ id: 'normal', statut: 'done' }),
      T({ id: 'interrompu', statut: 'error', etat_file: 'a_reprendre', repli_mistral: true }),
    ]))
    expect(screen.getAllByText(phrase)).toHaveLength(1)
    expect(screen.getByText(phrase).closest('li')).toHaveAttribute('data-traitement', 'repli')
  })

  it('un traitement terminé renvoie à SA réunion', async () => {
    const { surOuvrir } = monter(L([T({ statut: 'done', progression: 1,
      meeting: { name: 'a.md', meeting_id: 'M1', project_id: 'P' } })]))
    const lien = screen.getByRole('link', { name: translate('fr', 'traitements.open.aria', { titre: 'visio du 2 novembre' }) })
    expect(lien).toHaveAttribute('href', expect.stringContaining('reunion=M1'))
    await userEvent.click(lien)
    expect(surOuvrir).toHaveBeenCalledWith({ name: 'a.md', meeting_id: 'M1', project_id: 'P' })
    expect(screen.getByText('Terminé')).toBeInTheDocument()
  })

  it('un échec se dit en une phrase ; le détail brut est à part, sous un titre traduit', () => {
    monter(L([T({ statut: 'error', erreur: 'Traceback: boum' })]))
    const item = screen.getByRole('listitem')
    expect(within(item).getByText('Échec')).toBeInTheDocument()
    expect(item.querySelector('.traitement-echec-bloc p')).toHaveTextContent('Le traitement a échoué.')
    expect(item.querySelector('.traitement-echec-bloc p')).not.toHaveTextContent('Traceback')
    const detail = item.querySelector('details.traitement-echec-detail') as HTMLElement
    expect(within(detail).getByText('Détail technique')).toBeInTheDocument()
    expect(detail).toHaveTextContent('Traceback: boum')
    expect(detail).not.toHaveAttribute('open')                       // replié par défaut
  })

  it('un échec avec son code est dit dans la langue de l\'interface, jamais par le texte brut français', () => {
    localStorage.setItem('memoglyph.lang', 'en')
    render(<LangProvider initiale="en"><PanneauTraitements maintenant={MAINTENANT} surFermer={() => {}} surOuvrirReunion={() => {}}
      liste={L([T({ statut: 'error', erreur: 'Extraction vide : aucune unité retenue sur 3 appel(s) au modèle.',
        erreur_code: 'step.error.emptyExtraction' })])} /></LangProvider>)
    const item = screen.getByRole('listitem')
    expect(item.querySelector('.traitement-echec-bloc p')).toHaveTextContent('The model kept nothing from this meeting. Try another model.')
    expect(item.querySelector('.traitement-echec-bloc p')).not.toHaveTextContent(/Extraction vide/)
    expect(within(item).getByText('Technical detail')).toBeInTheDocument()   // le texte brut reste, à part et étiqueté
  })

  it('la nature figure sur la carte : deux cartes au même titre se distinguent', () => {
    monter(L([T({ id: 'a', nature: 'compte-rendu', etape: 1, etapes: 3 }), T({ id: 'b', nature: 'transcription', etape: 1, etapes: 5 })], 2, 0))
    const [cr, tr] = screen.getAllByRole('listitem')
    expect(cr.querySelector('.traitement-details')).toHaveTextContent(/^Compte rendu · Réunions AMI · étape 1 sur 3/)
    expect(tr.querySelector('.traitement-details')).toHaveTextContent(/^Transcription · Réunions AMI · étape 1 sur 5/)
  })

  it('la nature s\'écrit en anglais, et la nature générique n\'apparaît pas', () => {
    localStorage.setItem('memoglyph.lang', 'en')
    render(<LangProvider initiale="en"><PanneauTraitements maintenant={MAINTENANT} surFermer={() => {}} surOuvrirReunion={() => {}}
      liste={L([T({ id: 'a', nature: 'compte-rendu', etape: 1, etapes: 3 }), T({ id: 'g', nature: 'traitement', etape: null, etapes: null })], 2, 0)} /></LangProvider>)
    const [cr, generique] = screen.getAllByRole('listitem')
    expect(cr.querySelector('.traitement-details')).toHaveTextContent(/^Report · Réunions AMI · step 1 of 3/)
    expect(generique.querySelector('.traitement-details')).not.toHaveTextContent(/Job/)
  })

  it('un échec « trop d\'attente » est traduit à partir de son CODE, pas du texte brut', () => {
    monter(L([T({ statut: 'error', erreur: 'Ressources occupées : un autre traitement est en cours.',
      erreur_code: 'step.error.waitTooLong', erreur_params: { label: 'traitement' } })]))
    expect(screen.getByRole('listitem')).toHaveTextContent(/attente trop longue/i)
  })

  it('traduit le nom du projet de la réception (pas « Non classé » en anglais)', () => {
    localStorage.setItem('memoglyph.lang', 'en')
    render(<LangProvider initiale="en"><PanneauTraitements liste={L([T({ projet_nom: 'Non classé' })], 1, 0)}
      maintenant={MAINTENANT} surFermer={() => {}} surOuvrirReunion={() => {}} /></LangProvider>)
    expect(screen.getByRole('listitem')).toHaveTextContent('Unclassified')
    expect(screen.getByRole('listitem')).not.toHaveTextContent('Non classé')
  })

  it('« Tout voir » déplie l\'historique au-delà des terminés récents', async () => {
    const finis = [1, 2, 3, 4, 5, 6, 7].map((i) => T({ id: `f${i}`, titre: `fini ${i}`, statut: 'done', progression: 1 }))
    monter(L(finis))
    expect(screen.getAllByRole('listitem')).toHaveLength(5)
    await userEvent.click(screen.getByRole('button', { name: /tout voir \(7\)/i }))
    expect(screen.getAllByRole('listitem')).toHaveLength(7)
    await userEvent.click(screen.getByRole('button', { name: /voir moins/i }))
    expect(screen.getAllByRole('listitem')).toHaveLength(5)
  })

  it('n\'offre pas « Tout voir » quand il n\'y a rien de plus', () => {
    monter(L([T({ statut: 'done' })]))
    expect(screen.queryByRole('button', { name: /tout voir/i })).not.toBeInTheDocument()
  })

  it('rappelle que les traitements continuent si l\'on change d\'écran ou ferme l\'onglet', () => {
    monter(L([T()], 1, 0))
    expect(screen.getByText(/continuent si vous changez d’écran ou fermez l’onglet/i)).toBeInTheDocument()
  })

  it('dit qu\'il n\'y a rien, plutôt que de rester vide', () => {
    monter(L([]))
    expect(screen.getByText(/aucun traitement pour le moment/i)).toBeInTheDocument()
  })

  it('une nature sans titre (faits, voix, archives) se nomme par sa nature', () => {
    monter(L([T({ nature: 'faits', titre: '' })], 1, 0))
    expect(screen.getByText('Extraction des faits')).toBeInTheDocument()
  })

  it('se ferme par son bouton et par Échap', async () => {
    const { surFermer } = monter(L([T()], 1, 0))
    await userEvent.click(screen.getByRole('button', { name: /fermer les traitements/i }))
    await userEvent.keyboard('{Escape}')
    expect(surFermer).toHaveBeenCalledTimes(2)
  })

  it('Échap appartient à une fenêtre modale ouverte par-dessus (Partager, Appareils…)', async () => {
    const { surFermer } = monter(L([T()], 1, 0))
    const modale = document.createElement('div')
    modale.setAttribute('role', 'dialog')
    modale.setAttribute('aria-modal', 'true')
    document.body.appendChild(modale)
    await userEvent.keyboard('{Escape}')
    expect(surFermer).not.toHaveBeenCalled()
    modale.remove()
    await userEvent.keyboard('{Escape}')
    expect(surFermer).toHaveBeenCalledTimes(1)
  })

  it('continuité : un panneau réouvert liste le traitement toujours en cours', () => {
    const { unmount } = render(<LangProvider><PanneauTraitements liste={L([T()], 1, 0)} maintenant={MAINTENANT}
      surFermer={() => {}} surOuvrirReunion={() => {}} /></LangProvider>)
    unmount()
    monter(L([T()], 1, 0))
    expect(screen.getByText('visio du 2 novembre')).toBeInTheDocument()
  })
})


// ---------- annuler un traitement en attente de place ----------

describe('annuler un traitement en attente', () => {
  const attente = (extra: Partial<Traitement> = {}) => T({
    id: 'w1', statut: 'running', en_attente: true, etape: null, progression: 0, titre: 'Comité', ...extra })
  const annule = (extra: Partial<Traitement> = {}) => T({
    id: 'x1', statut: 'error', titre: 'Ancien envoi', progression: 0, etape: null, erreur: 'Traitement annulé.',
    erreur_code: 'step.error.cancelled', ...extra })

  function monterAnnulable(liste: ListeTraitements, annuler = vi.fn().mockResolvedValue(undefined), langue: 'fr' | 'en' = 'fr') {
    localStorage.setItem('memoglyph.lang', langue)
    const rafraichir = vi.fn()
    const rendu = render(
      <LangProvider initiale={langue}>
        <IndicateurTraitements liste={liste} ouvert surBasculer={() => {}} />
        <PanneauTraitements liste={liste} maintenant={MAINTENANT} surFermer={() => {}} surOuvrirReunion={() => {}}
                            annuler={annuler} rafraichir={rafraichir} />
      </LangProvider>, { wrapper: avecConfirmation })
    return { annuler, rafraichir, ...rendu }
  }

  it('le bouton « Annuler » n\'existe QUE pour un traitement qui attend sa place (running + en attente)', () => {
    monterAnnulable(L([
      attente({ id: 'a1', titre: 'Attend' }),
      T({ id: 'p1', titre: 'En réception', statut: 'pending', en_attente: true }),
      T({ id: 'r1', titre: 'Tourne' }),
      T({ id: 'd1', titre: 'Fini', statut: 'done', progression: 1 }),
      annule({ id: 'x2', titre: 'Déjà annulé' }),
    ], 1, 2))
    expect(screen.getAllByRole('button', { name: /^Annuler le traitement/ })).toHaveLength(1)
    expect(screen.getByRole('button', { name: translate('fr', 'traitements.cancel.aria', { titre: 'Attend' }) })).toBeInTheDocument()
  })

  it('porte un nom accessible avec le titre, et une cible tactile de classe dédiée', () => {
    monterAnnulable(L([attente()], 0, 1))
    const bouton = screen.getByRole('button', { name: translate('fr', 'traitements.cancel.aria', { titre: 'Comité' }) })
    expect(bouton).toHaveTextContent('Annuler')
    expect(bouton).toHaveClass('traitement-annuler')
  })

  it('une confirmation REFUSÉE ne change rien : ni appel, ni rafraîchissement, ni message', async () => {
    const { annuler, rafraichir } = monterAnnulable(L([attente()], 0, 1))
    await userEvent.click(screen.getByRole('button', { name: /^Annuler le traitement/ }))
    // La fenêtre dit le texte qui était celui de la boîte native : le titre et la phrase, nommée par l'action.
    expect(await fenetreDeConfirmation()).toHaveAccessibleName('Annuler ce traitement ?')
    expect(await phraseDeLaFenetre()).toBe('Le fichier envoyé ne sera pas traité.')
    expect(within(await fenetreDeConfirmation()).getByRole('button', { name: 'Annuler le traitement' })).toBeInTheDocument()
    expect(within(await fenetreDeConfirmation()).getByRole('button', { name: 'Garder le traitement' })).toBeInTheDocument()   // le bouton qui ferme ne répète pas « Annuler »
    await refuser(userEvent)
    aucuneFenetreDeConfirmation()
    expect(annuler).not.toHaveBeenCalled()
    expect(rafraichir).not.toHaveBeenCalled()
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
  })

  it('une confirmation ACCEPTÉE annule, relève la liste tout de suite et le dit dans une zone d\'état', async () => {
    const { annuler, rafraichir } = monterAnnulable(L([attente()], 0, 1))
    await userEvent.click(screen.getByRole('button', { name: /^Annuler le traitement/ }))
    await confirmerLaFenetre(userEvent)
    expect(annuler).toHaveBeenCalledWith('w1')
    await waitFor(() => expect(rafraichir).toHaveBeenCalledTimes(1))
    expect(screen.getByRole('status')).toHaveTextContent('Traitement annulé.')
  })

  it('un double clic n\'envoie qu\'une annulation (le bouton se désactive pendant la requête)', async () => {
    let finir: () => void = () => {}
    const annuler = vi.fn(() => new Promise<void>((resolve) => { finir = resolve }))
    monterAnnulable(L([attente()], 0, 1), annuler)
    const bouton = screen.getByRole('button', { name: /^Annuler le traitement/ })
    await userEvent.click(bouton)
    await userEvent.click(bouton)          // la fenêtre est déjà ouverte : pas de seconde fenêtre
    expect(screen.getAllByRole('dialog').filter((d) => d.getAttribute('aria-modal') === 'true')).toHaveLength(1)
    await confirmerLaFenetre(userEvent)
    await userEvent.click(bouton)          // la requête court : le bouton est désactivé
    expect(annuler).toHaveBeenCalledTimes(1)
    expect(bouton).toBeDisabled()
    aucuneFenetreDeConfirmation()
    await act(async () => { finir() })
  })

  it('après l\'annulation, le focus passe à la ligne suivante ; sans autre ligne, au déclencheur du panneau', async () => {
    const deux = monterAnnulable(L([attente({ id: 'w1', titre: 'Premier' }), attente({ id: 'w2', titre: 'Second' })], 0, 2))
    await userEvent.click(screen.getByRole('button', { name: translate('fr', 'traitements.cancel.aria', { titre: 'Premier' }) }))
    await confirmerLaFenetre(userEvent)
    await waitFor(() => expect(deux.rafraichir).toHaveBeenCalled())
    expect(document.activeElement).toBe(document.querySelector('[data-traitement="w2"]'))
    deux.unmount()

    monterAnnulable(L([attente({ id: 'w1', titre: 'Seul' })], 0, 1))
    await userEvent.click(screen.getByRole('button', { name: translate('fr', 'traitements.cancel.aria', { titre: 'Seul' }) }))
    await confirmerLaFenetre(userEvent)
    await waitFor(() => expect(document.activeElement).toBe(document.querySelector('.indicateur-traitements')))
  })

  it('perdre la course (le traitement a obtenu sa place) se dit en une phrase, sans texte brut, et relève la liste', async () => {
    const annuler = vi.fn().mockRejectedValue(new AnnulationError('impossible', 'running'))
    const { rafraichir } = monterAnnulable(L([attente()], 0, 1), annuler)
    await userEvent.click(screen.getByRole('button', { name: /^Annuler le traitement/ }))
    await confirmerLaFenetre(userEvent)
    await waitFor(() => expect(rafraichir).toHaveBeenCalledTimes(1))
    const etat = screen.getByRole('status')
    expect(etat).toHaveTextContent('Ce traitement ne peut plus être annulé.')
    expect(etat).not.toHaveTextContent(/HTTP|409|running|impossible/)
  })

  it('un traitement déjà oublié du serveur (404) se dit aussi, et la liste est relevée', async () => {
    const annuler = vi.fn().mockRejectedValue(new AnnulationError('introuvable', ''))
    const { rafraichir } = monterAnnulable(L([attente()], 0, 1), annuler)
    await userEvent.click(screen.getByRole('button', { name: /^Annuler le traitement/ }))
    await confirmerLaFenetre(userEvent)
    await waitFor(() => expect(rafraichir).toHaveBeenCalledTimes(1))
    expect(screen.getByRole('status')).toHaveTextContent('Ce traitement n’existe plus.')
  })

  it('une autre panne dit « L\'annulation a échoué », sans montrer l\'erreur brute', async () => {
    const annuler = vi.fn().mockRejectedValue(new Error('HTTP 500: boum'))
    monterAnnulable(L([attente()], 0, 1), annuler)
    await userEvent.click(screen.getByRole('button', { name: /^Annuler le traitement/ }))
    await confirmerLaFenetre(userEvent)
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('L’annulation a échoué. Réessayez.'))
    expect(screen.getByRole('status')).not.toHaveTextContent(/HTTP|boum/)
  })

  it('une ligne annulée : pastille neutre « Annulé », dans « Récemment terminés », sans lien ni détail technique', () => {
    monterAnnulable(L([annule({ meeting: { name: 'a.md', meeting_id: 'M1', project_id: 'P' } })], 0, 0))
    const ligne = screen.getByText('Ancien envoi').closest('li') as HTMLElement
    // Rangée sous « Terminés récemment », jamais parmi les traitements actifs.
    expect(ligne.closest('ul')?.previousElementSibling).toHaveTextContent('Terminés récemment')
    expect(screen.queryByRole('heading', { name: 'En cours et en attente' })).not.toBeInTheDocument()
    const pastille = within(ligne).getByText('Annulé')
    expect(pastille.closest('.traitement-etat')).toHaveClass('etat-annule')
    expect(within(ligne).queryByRole('link')).not.toBeInTheDocument()                   // pas d'« Ouvrir la réunion »
    expect(ligne.querySelector('details, .traitement-echec-bloc')).toBeNull()           // ni bloc d'échec ni détail technique
    expect(ligne).not.toHaveTextContent(/Échec|Détail technique|Traitement annulé/)     // ni vocabulaire d'échec
    expect(within(ligne).queryByRole('button', { name: /Annuler/ })).not.toBeInTheDocument()
  })

  it('en anglais : tous les libellés nouveaux', async () => {
    const annuler = vi.fn().mockResolvedValue(undefined)
    monterAnnulable(L([attente({ titre: 'Board' }), annule({ id: 'x9', titre: 'Old upload' })], 0, 1), annuler, 'en')
    expect(within(screen.getByText('Old upload').closest('li') as HTMLElement).getByText('Cancelled')).toBeInTheDocument()
    const bouton = screen.getByRole('button', { name: 'Cancel job “Board”' })
    expect(bouton).toHaveTextContent('Cancel')
    await userEvent.click(bouton)
    expect(await fenetreDeConfirmation()).toHaveAccessibleName('Cancel this job?')
    expect(await phraseDeLaFenetre()).toBe('The file you sent will not be processed.')
    expect(within(await fenetreDeConfirmation()).getByRole('button', { name: 'Cancel the job' })).toBeInTheDocument()
    await confirmerLaFenetre(userEvent)
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Job cancelled.'))
  })
})

describe('le focus après une annulation qui n\'a pas eu lieu', () => {
  const attente = (extra: Partial<Traitement> = {}) => T({
    id: 'w1', statut: 'running', en_attente: true, etape: null, progression: 0, titre: 'Comité', ...extra })

  it.each([
    ['la course perdue (409)', new AnnulationError('impossible', 'running')],
    ['un traitement oublié (404)', new AnnulationError('introuvable', '')],
    ['une panne', new Error('HTTP 500: boum')],
  ])('après %s, le focus va au TITRE du panneau, puis y reste quand la liste relevée retire le bouton', async (_nom, refus) => {
    const annuler = vi.fn().mockRejectedValue(refus)
    const surFermer = () => {}, surOuvrir = () => {}
    const monter = (liste: ListeTraitements) => (
      <LangProvider initiale="fr"><PanneauTraitements liste={liste} maintenant={MAINTENANT} surFermer={surFermer}
        surOuvrirReunion={surOuvrir} annuler={annuler} rafraichir={() => {}} /></LangProvider>)
    const { rerender } = render(monter(L([attente()], 0, 1)), { wrapper: avecConfirmation })

    await userEvent.click(screen.getByRole('button', { name: /^Annuler le traitement/ }))
    await confirmerLaFenetre(userEvent)

    const titre = screen.getByRole('heading', { name: 'Traitements', level: 2 })
    await waitFor(() => expect(document.activeElement).toBe(titre))
    // La liste relevée : le traitement a obtenu sa place, le bouton n'existe plus ; le focus ne tombe pas sur le document.
    rerender(monter(L([attente({ en_attente: false, progression: 0.1, etape: 1 })], 1, 0)))
    expect(screen.queryByRole('button', { name: /^Annuler le traitement/ })).not.toBeInTheDocument()
    expect(document.activeElement).toBe(titre)
    expect(document.activeElement).not.toBe(document.body)
  })
})


describe('chargement et échec de la liste des traitements', () => {
  const panneau = (props: Partial<ComponentProps<typeof PanneauTraitements>> = {}, langue: 'fr' | 'en' = 'fr') => (
    <LangProvider initiale={langue}>
      <PanneauTraitements liste={null} maintenant={MAINTENANT} surFermer={() => {}} surOuvrirReunion={() => {}} {...props} />
    </LangProvider>
  )

  it('tant qu’aucune liste n’est arrivée, il attend et ne dit pas « aucun traitement »', () => {
    render(panneau({ etat: 'chargement' }))
    expect(screen.getByText('Chargement des traitements…')).toBeInTheDocument()
    expect(screen.queryByText('Aucun traitement pour le moment.')).toBeNull()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('si la première relève échoue, il le dit et propose « Réessayer », qui relève la liste', async () => {
    const user = userEvent.setup()
    const rafraichir = vi.fn()
    render(panneau({ etat: 'echec', rafraichir }))

    expect(screen.getByRole('alert')).toHaveTextContent('Les traitements n’ont pas pu être chargés.')
    expect(screen.queryByText('Aucun traitement pour le moment.')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Réessayer' }))
    expect(rafraichir).toHaveBeenCalledTimes(1)
  })

  it('témoin : une liste réellement vide dit « aucun traitement », sans alerte', () => {
    render(panneau({ liste: L([], 0, 0), etat: 'ok' }))
    expect(screen.getByText('Aucun traitement pour le moment.')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('une liste déjà reçue reste affichée quand une relève échoue : une ligne le dit une fois, elle disparaît au succès', () => {
    const { rerender } = render(panneau({ liste: L([T()], 1, 0), etat: 'echec' }))
    expect(screen.getByText('visio du 2 novembre')).toBeInTheDocument()
    const ligne = screen.getByText('La liste n’a pas pu être mise à jour.')
    expect(screen.queryByRole('alert')).toBeNull()
    // Une SEULE zone d'annonce : la ligne vit dans la zone d'état existante (celle des messages d'annulation), pas dans une seconde.
    expect(screen.getAllByRole('status')).toHaveLength(1)
    expect(screen.getByRole('status')).toHaveTextContent('La liste n’a pas pu être mise à jour.')

    // Un nouvel échec de la relève (une liste neuve, le même état) ne ré-annonce pas la ligne : c'est le même nœud.
    rerender(panneau({ liste: L([T()], 1, 0), etat: 'echec' }))
    expect(screen.getByText('La liste n’a pas pu être mise à jour.')).toBe(ligne)

    rerender(panneau({ liste: L([T()], 1, 0), etat: 'ok' }))
    expect(screen.queryByText('La liste n’a pas pu être mise à jour.')).toBeNull()
    expect(screen.getByText('visio du 2 novembre')).toBeInTheDocument()
  })

  it('un échec de relève en arrière-plan ne déplace pas le focus', () => {
    const ailleurs = document.createElement('button')
    document.body.appendChild(ailleurs)
    ailleurs.focus()
    render(panneau({ etat: 'echec', rafraichir: vi.fn() }))
    expect(document.activeElement).toBe(ailleurs)
    document.body.removeChild(ailleurs)
  })

  it('un second échec qui suit le « Réessayer » de la personne redonne le focus au bouton', async () => {
    const user = userEvent.setup()
    const rafraichir = vi.fn()
    const { rerender } = render(panneau({ etat: 'echec', rafraichir }))
    await user.click(screen.getByRole('button', { name: 'Réessayer' }))

    rerender(panneau({ etat: 'chargement', rafraichir }))
    rerender(panneau({ etat: 'echec', rafraichir }))
    expect(screen.getByRole('button', { name: 'Réessayer' })).toHaveFocus()
  })

  it('en anglais, l’attente, l’échec et la reprise sont en anglais', () => {
    const { rerender } = render(panneau({ etat: 'chargement' }, 'en'))
    expect(screen.getByText('Loading processing runs…')).toBeInTheDocument()
    rerender(panneau({ etat: 'echec', rafraichir: vi.fn() }, 'en'))
    expect(screen.getByRole('alert')).toHaveTextContent('Processing runs could not be loaded.')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
    rerender(panneau({ liste: L([T()], 1, 0), etat: 'echec' }, 'en'))
    expect(screen.getByText('The list could not be refreshed.')).toBeInTheDocument()
  })
})


describe('le détail technique d’un échec selon le compte', () => {
  const echec = L([T({ statut: 'error', erreur: 'Traceback: boum-brut' })])
  const monterPour = (admin: boolean) => render(
    <LangProvider>
      <SessionContext.Provider value={{ utilisateur: { identifiant: 'alice', admin }, deconnexion: async () => {} }}>
        <PanneauTraitements liste={echec} maintenant={MAINTENANT} surFermer={() => {}} surOuvrirReunion={() => {}} />
      </SessionContext.Provider>
    </LangProvider>,
  )

  it('un administrateur voit la phrase et le détail, replié, sous le titre traduit', () => {
    monterPour(true)
    const item = screen.getByRole('listitem')
    expect(item.querySelector('.traitement-echec-bloc p')).toHaveTextContent('Le traitement a échoué.')
    const detail = item.querySelector('details') as HTMLDetailsElement
    expect(detail.open).toBe(false)
    expect(within(detail).getByText('Détail technique')).toBeInTheDocument()
    expect(detail).toHaveTextContent('Traceback: boum-brut')
  })

  it('un compte qui n’est pas administrateur ne voit que la phrase : le détail n’est pas dans le DOM', () => {
    monterPour(false)
    const item = screen.getByRole('listitem')
    expect(item.querySelector('.traitement-echec-bloc p')).toHaveTextContent('Le traitement a échoué.')
    expect(item.querySelector('details')).toBeNull()
    expect(screen.queryByText(/boum-brut|Traceback/)).toBeNull()
    expect(document.body.textContent).not.toMatch(/boum-brut|Détail technique/)
  })
})
