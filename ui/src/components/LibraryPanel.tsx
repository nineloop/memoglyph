import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { RefObject } from 'react'
import type { LibraryQuery, Meeting, Partage, Project } from '../api'
import { archiveMeeting, getLanguages, getMeetings, moveMeeting, porteeDocument } from '../api'
import { libelleProjet } from '../lib/libelleProjet'
import { nomLangue } from '../lib/i18n'
import { displayMeetingTitle, reunionDepuisApi, secondesReunion, voisines } from '../lib/meetings'
import { debutSemaineLocale } from '../lib/dates'
import { FilAriane } from './FilAriane'
import { NavigationReunion } from './NavigationReunion'
import { MeetingView } from './MeetingView'
import { LigneReunion } from './LigneReunion'
import { MenuBibliotheque } from './MenuBibliotheque'
import { ProjetsListe } from './ProjetsPanel'
import { LIBELLES_TRI, ReglagesListe } from './TriReunions'
import type { TriReunions } from './TriReunions'
import { Icon } from './Icon'
import { useLatestRequest } from '../lib/latestRequest'
import { Button, EmptyState, EtatEchec, Skeleton } from '../design/primitives'
import { derniereEcoute, useAudio } from '../audio/AudioProvider'
import { useLang } from '../lib/langContext'
import { useConfirmer } from '../design/Confirmation'
import { phraseDErreur } from '../lib/erreurs'
import { usePartage } from '../lib/partage'
import { useTraitementsCourants } from '../lib/traitementsContext'
import { etatAffiche } from '../lib/traitements'
import { useRelanceVoix } from '../lib/useRelanceVoix'
import { pluralKey } from '../lib/i18n'
import { typeReunionConnu, type TypeReunion } from '../lib/typesReunion'
import { TypeProjet } from './TypeProjet'

function mmss(total: number): string {
  const s = Math.floor(total % 60)
  const m = Math.floor(total / 60)
  return `${m}:${String(s).padStart(2, '0')}`
}

const FILTRES_CR = ['all', 'without', 'with'] as const
type FiltreCR = typeof FILTRES_CR[number]

type LibProps = {
  reloadKey: number
  viewScope?: string
  projects?: Project[]
  recus?: Partage[]
  onChanged?: () => void
  /** Bascule vers l'onglet Doublons — la comparaison n'appartient PAS à la navigation. */
  onVoirDoublons?: () => void
  /** Action de l'état vide : la navigation reste pilotée par le shell. */
  onTranscrire?: () => void
  /** Document créé à ouvrir une fois son agrégat réunion chargé. */
  openDocumentName?: string | null
  onInitialMeetingOpened?: () => void
  /** Réunion à ouvrir, par `meeting_id` — vient de l'URL. */
  openMeetingId?: string | null
  /** Remonte la réunion ouverte au parent, pour que l'URL la porte. */
  onMeetingChanged?: (id: string | null) => void
  /** Onglet de réunion imposé par l'URL, et son écho vers le parent. */
  meetingTab?: string | null
  onMeetingTabChange?: (onglet: string) => void
  /** Ouvre un projet depuis le menu ou le fil d’Ariane d’une réunion. */
  onSelectProject?: (id: string) => void
  onNouveauProjet?: () => void
  boutonProjet?: RefObject<HTMLButtonElement | null>
  /** Nom du projet consulté. */
  titre?: string
  proprietaire?: string
  typeProjet?: string | null
  surChangerType?: (type: TypeReunion) => Promise<void>
  /**
   * Avec qui le projet consulté est partagé. `undefined` : on ne sait pas, ou le projet ne se
   * partage pas (réception, « tous mes projets », lecture seule) — la ligne n'est alors pas écrite.
   */
  partageAvec?: string[]
  /** Ouvre le partage du projet consulté (propriétaire seulement). */
  onPartager?: () => void
}

export function LibraryPanel({
  reloadKey, viewScope = '', projects = [], recus = [], onChanged, onVoirDoublons, onTranscrire,
  openDocumentName, onInitialMeetingOpened, openMeetingId, onMeetingChanged,
  meetingTab, onMeetingTabChange, onSelectProject, onNouveauProjet, boutonProjet, titre, proprietaire,
  typeProjet, surChangerType, partageAvec, onPartager,
}: LibProps) {
  const { t, lang } = useLang()
  const confirmer = useConfirmer()
  // Lecture seule (partage reçu) : ni classer, ni archiver.
  const { lectureSeule } = usePartage()
  const { liste: traitements, suivre } = useTraitementsCourants()
  const [meetings, setMeetings] = useState<Meeting[]>([])
  const [languages, setLanguages] = useState<string[]>([])
  const [q, setQ] = useState('')
  const [tri, setTri] = useState<TriReunions>('recent')
  const [language, setLanguage] = useState('')
  const [filtreCR, setFiltreCR] = useState<FiltreCR>('all')
  const [selected, setSelected] = useState<string | null>(openMeetingId ?? null)
  const [redactionPour, setRedactionPour] = useState<string | null>(null)
  const [menuListe, setMenuListe] = useState<'projets' | 'tri' | 'type' | null>(null)
  const [typeApplique, setTypeApplique] = useState<{ type: TypeReunion; nombre?: number } | null>(null)
  const basculerProjets = useCallback((ouvert: boolean) => {
    setMenuListe((courant) => ouvert ? 'projets' : courant === 'projets' ? null : courant)
  }, [])
  const basculerTri = useCallback((ouvert: boolean) => {
    setMenuListe((courant) => ouvert ? 'tri' : courant === 'tri' ? null : courant)
  }, [])
  const basculerType = useCallback((ouvert: boolean) => {
    setMenuListe((courant) => ouvert ? 'type' : courant === 'type' ? null : courant)
  }, [])

  // Toute ouverture ou fermeture remonte au parent, qui la sérialise dans
  // l'URL. Passer par une fonction unique plutôt que d'appeler `setSelected`
  // en cinq endroits : un seul de ces endroits oublié laisserait l'URL mentir.
  const choisir = useCallback((id: string | null) => {
    setSelected(id)
    setRedactionPour(null)
    onMeetingChanged?.(id)
  }, [onMeetingChanged])

  // Le parent impose une réunion (retour arrière, lien partagé).
  useEffect(() => {
    setSelected((precedent) =>
      precedent === (openMeetingId ?? null) ? precedent : openMeetingId ?? null)
  }, [openMeetingId])
  const [loading, setLoading] = useState(true)
  // `error` ne dit que l'échec d'une ACTION (déplacer, archiver) : la liste reste affichée.
  const [error, setError] = useState('')
  // L'échec d'une ACTION (déplacer, archiver) : un état à part, que le rechargement de la liste n'efface pas.
  const [erreurAction, setErreurAction] = useState('')
  // L'échec du CHARGEMENT remplace la liste : « vide » ne s'affiche que quand le chargement a abouti.
  const [echecChargement, setEchecChargement] = useState(false)
  const requete = useMemo<LibraryQuery>(() => ({
    sort: 'date', order: 'desc', viewScope,
  }), [viewScope])
  // La requête chargée permet de conserver ses lignes lors d'un rafraîchissement du même résultat.
  const [requeteChargee, setRequeteChargee] = useState<LibraryQuery | null>(null)
  // L'échec qui SUIT le « Réessayer » de la personne reçoit le focus (le bouton se remonte) ; un autre ne le prend pas.
  const [apresReprise, setApresReprise] = useState(false)
  const [relance, setRelance] = useState(0)
  const rechargerReunions = useCallback(() => setRelance((n) => n + 1), [])
  const relanceVoixDe = useRelanceVoix(lectureSeule, rechargerReunions)
  const rapportsVus = useRef(new Set<string>())
  const redactions = useMemo(() => {
    const parDocument = new Map<string, 'en_attente' | 'en_cours'>()
    for (const traitement of traitements?.traitements ?? []) {
      if (traitement.nature !== 'compte-rendu' || !traitement.document_id) continue
      const etat = etatAffiche(traitement)
      if (etat === 'en_cours' || (etat === 'en_attente' && !parDocument.has(traitement.document_id))) {
        parDocument.set(traitement.document_id, etat)
      }
    }
    return parDocument
  }, [traitements])
  useEffect(() => {
    const nouveaux = (traitements?.traitements ?? []).filter((tr) =>
      tr.nature === 'compte-rendu' && etatAffiche(tr) === 'termine' && !rapportsVus.current.has(tr.id))
    if (!nouveaux.length) return
    nouveaux.forEach((tr) => rapportsVus.current.add(tr.id))
    rechargerReunions()
  }, [traitements, rechargerReunions])
  const repriseDemandee = useRef(false)
  const reessayer = useCallback(() => { repriseDemandee.current = true; setRelance((n) => n + 1) }, [])
  const [actionMenu, setActionMenu] = useState<string | null>(null)
  const [beginMeetings, isCurrentMeetings, invalidateMeetings] = useLatestRequest()
  const normaliserTitre = (texte: string) => texte.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLocaleLowerCase(lang)
  const mot = normaliserTitre(q.trim())
  const fichierAnnules = !lectureSeule && !language && filtreCR === 'all'
    ? traitements?.traitements.filter((tr) => tr.etat_file === 'annule' && tr.nature === 'transcription'
      && (viewScope === 'all' || tr.projet_id === (viewScope || projects.find((p) => p.kind === 'inbox')?.id))
      && normaliserTitre(tr.titre).includes(mot)) ?? []
    : []

  useEffect(() => { getLanguages().then(setLanguages).catch(() => {}) }, [reloadKey])

  useEffect(() => {
    const request = beginMeetings()
    setLoading(true)
    setEchecChargement(false)
    setApresReprise(repriseDemandee.current)
    repriseDemandee.current = false
    getMeetings(requete)
      .then((r) => {
        if (isCurrentMeetings(request)) { setMeetings(r); setError(''); setRequeteChargee(requete) }
      })
      .catch(() => {
        if (isCurrentMeetings(request)) setEchecChargement(true)
      })
      .finally(() => { if (isCurrentMeetings(request)) setLoading(false) })
    return () => invalidateMeetings(request)
  }, [beginMeetings, invalidateMeetings, isCurrentMeetings, reloadKey, relance, requete])

  useEffect(() => {
    if (!actionMenu) return
    const close = () => setActionMenu(null)
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') close()
    }
    window.addEventListener('click', close)
    window.addEventListener('keydown', closeOnEscape)
    return () => {
      window.removeEventListener('click', close)
      window.removeEventListener('keydown', closeOnEscape)
    }
  }, [actionMenu])

  // La portée vient du document RETENU de la réunion, pas de `viewScope` : une
  // réunion listée en portée `all` appartient à un projet précis, et c'est ce
  // projet-là qui la localise.
  async function move(meetingId: string, target: string, portee: string) {
    setErreurAction('')
    try {
      await moveMeeting(meetingId, target, portee)
      setActionMenu(null)
    } catch (e) {
      setErreurAction(phraseDErreur(t, lang, e, t('library.moveFailed')))
    }
    onChanged?.()
  }

  async function remove(meetingId: string, title: string, portee: string) {
    const ok = await confirmer({ titre: t('library.archiveMeeting.titre', { titre: title }), phrase: t('library.archiveMeeting.confirm'), libelleAction: t('library.menu.archive') })
    if (!ok) return
    setErreurAction('')
    try {
      await archiveMeeting(meetingId, portee)
    } catch (e) {
      setErreurAction(phraseDErreur(t, lang, e, t('library.archiveIncomplete')))
    }
    onChanged?.()
  }

  // Une ligne = une RÉUNION, pas un document. La clé stable est `meeting_id` ;
  // le nom du média reste un simple libellé humain.
  const reunions = useMemo(() => {
    const lignes = meetings.map(reunionDepuisApi)
    if (tri === 'titre') return lignes.sort((a, b) =>
      displayMeetingTitle(a.titre, a.source).localeCompare(displayMeetingTitle(b.titre, b.source), lang))
    if (tri === 'duree') return lignes.sort((a, b) => (secondesReunion(b.duree) ?? -1) - (secondesReunion(a.duree) ?? -1))
    const sens = tri === 'ancien' ? 1 : -1
    const instant = (date?: string | null) => Date.parse(date ?? '') || 0
    return lignes.sort((a, b) => {
      if (!a.date || !b.date) return Number(!a.date) - Number(!b.date)
      const jours = a.date.slice(0, 10).localeCompare(b.date.slice(0, 10))
      return sens * (jours || instant(a.genereLe) - instant(b.genereLe))
    })
  }, [meetings, tri, lang])
  const cherchees = reunions.filter((reunion) =>
    (!language || reunion.langue === language) &&
    (!mot || normaliserTitre(displayMeetingTitle(reunion.titre, reunion.source)).includes(mot)))
  const visibles = filtreCR === 'all' ? cherchees : cherchees.filter((reunion) =>
    (reunion.comptesRendus.length > 0) === (filtreCR === 'with'))
  const count = visibles.length
  const nAvec = cherchees.filter((reunion) => reunion.comptesRendus.length > 0).length
  const nombreRapportsProjet = requeteChargee === requete && !echecChargement
    ? reunions.filter((reunion) => reunion.comptesRendus.length > 0).length : undefined
  const nombres = { all: cherchees.length, without: cherchees.length - nAvec, with: nAvec }
  const lignes = visibles.map((meeting) => {
    const etats = meeting.transcripts.map((transcript) => transcript.id && redactions.get(transcript.id))
    const redaction = etats.includes('en_cours') ? 'en_cours' : etats.includes('en_attente') ? 'en_attente' : undefined
    const relance = relanceVoixDe(meeting)
    return { meeting, redaction, relance, active: redaction === 'en_cours' || relance.attente === 'en_cours' } as const
  })
  const enCours = lignes.filter((ligne) => ligne.active)
  const autres = lignes.filter((ligne) => !ligne.active)
  const lundi = debutSemaineLocale(new Date())
  const groupesDate = [
    { titre: 'library.group.week', lignes: autres.filter(({ meeting }) => meeting.date.slice(0, 10) >= lundi) },
    { titre: 'library.group.earlier', lignes: autres.filter(({ meeting }) => meeting.date.slice(0, 10) < lundi) },
  ] as const
  const groupes = [
    { titre: 'library.group.active' as const, lignes: enCours },
    ...(tri === 'recent' ? groupesDate : tri === 'ancien' ? [...groupesDate].reverse() : [{ titre: null, lignes: autres }]),
  ]
  const afficherChargement = loading && (
    requeteChargee !== requete || apresReprise || (count === 0 && fichierAnnules.length === 0)
  )

  const audio = useAudio()
  // Accueil « reprendre » : le dernier document écouté, s'il vit dans une
  // réunion visible ici. Masqué quand un lecteur tourne déjà — le mini-lecteur
  // porte alors « en cours d'écoute » et un doublon n'apporterait rien.
  const reprise = useMemo(() => {
    if (audio.track) return null
    const rec = derniereEcoute()
    if (!rec) return null
    const cible = reunions.find((m) =>
      [...m.transcripts, ...m.comptesRendus].some((d) => d.name === rec.name))
    return cible ? { rec, cible } : null
  }, [audio.track, reunions])

  function reprendre() {
    if (!reprise) return
    // Reprise à la position sauvegardée (aucun `startAt`) et lecture immédiate.
    audio.play({ name: reprise.rec.name, scope: reprise.rec.scope, title: reprise.rec.title },
      { autoplay: true })
    onMeetingTabChange?.('transcript')
    choisir(reprise.cible.cle)
  }

  useEffect(() => {
    if (!openDocumentName || loading) return
    const target = reunions.find((meeting) =>
      [...meeting.transcripts, ...meeting.comptesRendus].some(
        (document) => document.name === openDocumentName,
      ),
    )
    if (target) choisir(target.cle)
    onInitialMeetingOpened?.()
  }, [loading, openDocumentName, onInitialMeetingOpened, reunions, choisir])

  const filtresActifs = Boolean(mot || language || filtreCR !== 'all')
  function reinitialiser() {
    setQ(''); setLanguage(''); setFiltreCR('all'); setTri('recent')
  }

  const ouverte = selected ? reunions.find((m) => m.cle === selected) : undefined
  if (ouverte) {
    // Le fil d'Ariane et les flèches suivent le projet de la RÉUNION, pas le projet consulté :
    // ouverte depuis « Tous mes projets », elle garde pour voisines celles de son projet.
    const idProjet = ouverte.retenu.project_id
    const projetDeLaReunion = projects.find((p) => p.id === idProjet)
    const { precedente, suivante } = voisines(reunions, ouverte.cle)
    const voisine = (r?: typeof precedente) => r && { cle: r.cle, titre: displayMeetingTitle(r.titre, r.source) }
    return <MeetingView key={ouverte.cle} reunion={ouverte} onBack={() => choisir(null)}
                        typeProjet={projetDeLaReunion?.genre}
                        relanceVoix={relanceVoixDe(ouverte)}
                        initialTab={meetingTab} onTabChange={onMeetingTabChange}
                        onVoirDoublons={onVoirDoublons} onChanged={onChanged}
                        ariane={
                          <FilAriane
                            // Un projet reçu n'est pas dans `projects` : on garde son niveau avec le nom de la réunion.
                            projet={idProjet ? { id: idProjet, nom: libelleProjet(projetDeLaReunion?.name ?? ouverte.projet, t, projetDeLaReunion?.kind) } : undefined}
                            reunion={displayMeetingTitle(ouverte.titre, ouverte.source)}
                            surBibliotheque={() => { choisir(null); onSelectProject?.('all') }}
                            surProjet={() => { choisir(null); if (idProjet) onSelectProject?.(idProjet) }} />
                        }
                        navigation={
                          <NavigationReunion precedente={voisine(precedente)} suivante={voisine(suivante)}
                                             surAller={choisir} />
                        } />
  }

  return (
    <section className="library-card">
      <div className="library-heading">
        <h1>{t('library.title')}</h1>
        {!echecChargement && requeteChargee && (
          <p className="muted small">{t(pluralKey('library.count', count, lang), { n: count })}</p>
        )}
      </div>

      {error && <p className="error"><Icon name="error" /> {error}</p>}
      {erreurAction && <p className="error" role="alert"><Icon name="error" /> {erreurAction}</p>}

      {reprise && (() => {
        // Titre HUMAIN de la réunion cible plutôt que celui stocké au fil de la
        // lecture (qui pouvait être un slug, selon l'endroit d'où l'écoute est
        // partie). La cible est déjà résolue : on s'aligne sur la bibliothèque.
        const titre = displayMeetingTitle(reprise.cible.titre, reprise.cible.source)
        return (
          <button type="button" className="reprise-hero" onClick={reprendre}
                  aria-label={t('library.resume.aria', { titre, temps: mmss(reprise.rec.at) })}>
            <span className="reprise-play"><Icon name="play" /></span>
            <span className="reprise-corps">
              <span className="reprise-eyebrow">{t('library.resume.eyebrow')}</span>
              <span className="reprise-titre">{titre}</span>
            </span>
            <span className="reprise-temps">{t('library.resume.at', { temps: mmss(reprise.rec.at) })}</span>
          </button>
        )
      })()}

      <div className="library-tools">
        <div className="library-filtres">
          <div className="seg" role="group" aria-label={t('library.filter.reports')}>
            {FILTRES_CR.map((filtre) => (
              <button key={filtre} type="button" className={`seg-btn ${filtre === filtreCR ? 'on' : ''}`}
                      aria-label={t(`library.report.${filtre}`)} aria-pressed={filtre === filtreCR}
                      aria-description={requeteChargee === requete && !echecChargement
                        ? t(pluralKey('library.count', nombres[filtre], lang), { n: nombres[filtre] }) : undefined}
                      onClick={() => { setFiltreCR(filtre); setRedactionPour(null) }}>
                {filtre === 'with'
                  ? <><span className="library-avec-court">{t('library.report.withShort')}</span><span className="library-avec-long">{t('library.report.with')}</span></>
                  : t(`library.report.${filtre}`)}
                {requeteChargee === requete && !echecChargement && <span className="library-filter-count" aria-hidden="true">{nombres[filtre]}</span>}
              </button>
            ))}
          </div>
          <div className="library-filtres-projet">
            {onSelectProject && (
              <MenuBibliotheque titre={t('nav.group.projects')} libelle={titre ?? t('scope.allMine')}
                ouvert={menuListe === 'projets'} surBasculer={basculerProjets} bouton={boutonProjet}
                enfantsBouton={<><Icon name="folder" /><span>{titre ?? t('scope.allMine')}</span><Icon name="chevron-down" /></>}
                enfants={(fermer) => (
                  <nav className="projets-nav menu-bibliotheque-corps" aria-label={t('nav.panel.aria')}>
                    <ProjetsListe projets={projects} recus={recus} consulte={viewScope} dansMenu
                      surConsulter={(cible) => {
                        fermer()
                        onSelectProject(cible)
                      }}
                      surNouveau={() => { fermer(); onNouveauProjet?.() }} />
                  </nav>
                )} />
            )}
            {titre && typeReunionConnu(typeProjet) && (
              <TypeProjet projet={titre} type={typeProjet} nombreRapports={nombreRapportsProjet}
                ouvert={menuListe === 'type'} surBasculer={basculerType}
                surAppliquer={lectureSeule ? undefined : surChangerType}
                surApplique={(type) => setTypeApplique({ type, nombre: nombreRapportsProjet })} />
            )}
            {onPartager && (
              <button type="button" className="icon-action library-partage" aria-label={t('share.button')}
                      title={t('share.button')} onClick={onPartager}><Icon name="share" /></button>
            )}
            {!!partageAvec?.length && <span className="small muted">{t('library.project.with', { noms: partageAvec.join(', ') })}</span>}
            {proprietaire && <span className="small muted">{t('library.project.from', { nom: proprietaire })}</span>}
            {lectureSeule && <span className="library-lecture-seule small"><Icon name="read-only" /> {t('nav.project.readOnly')}</span>}
          </div>
          <MenuBibliotheque titre={t('library.sort.filter')} libelle={t('library.sort.filter')}
            ouvert={menuListe === 'tri'} surBasculer={basculerTri} actif={tri !== 'recent' || !!language || !!mot}
            enfantsBouton={<Icon name="sort" />}
            enfants={(fermer) => <ReglagesListe mot={q} surMot={setQ} tri={tri} surTri={setTri}
              langues={languages} langue={language} surLangue={setLanguage}
              actualiser={onChanged && (() => { fermer(); onChanged() })} />} />
        </div>
        {(tri !== 'recent' || language || mot) && (
          <div className="library-jetons">
            {[
              { cle: 'tri', texte: tri !== 'recent' ? t(LIBELLES_TRI[tri]) : '', retirer: () => setTri('recent') },
              { cle: 'langue', texte: language ? nomLangue(language, lang) : '', retirer: () => setLanguage('') },
              { cle: 'mot', texte: mot ? t('text.quote', { texte: q.trim() }) : '', retirer: () => setQ('') },
            ].filter(({ texte }) => texte).map(({ cle, texte, retirer }) => (
              <button type="button" key={cle} className="chip" aria-label={t('library.filter.remove', { filtre: texte })}
                      onClick={retirer}>{texte}<Icon name="close" /></button>
            ))}
          </div>
        )}
      </div>

      {typeApplique && (
        <div className="type-projet-notice">
          <div role="status">
            <strong>{t('project.type.changed', { type: t(`project.type.name.${typeApplique.type}`) })}</strong>{' '}
            {typeApplique.nombre
              ? t(pluralKey('project.type.notice', typeApplique.nombre, lang), { n: typeApplique.nombre })
              : t('project.type.notice.zero')}
          </div>
          <button type="button" className="icon-action" aria-label={t('regenerer.close')}
                  onClick={() => setTypeApplique(null)}><Icon name="close" /></button>
        </div>
      )}

      {!afficherChargement && !echecChargement && fichierAnnules.length > 0 && (
        <ul className="meeting-list" aria-label={t('traitements.state.cancelled')}>
          {fichierAnnules.map((tr) => (
            <li className="meeting-row traitement-fichier-annule" key={tr.id}>
              <strong className="meeting-title">{tr.titre}</strong>
              <p>{t('traitements.cancelled.message')} {t('traitements.file.kept')}</p>
              <button type="button" className="btn" onClick={suivre}>{t('traitements.confirm.follow')}</button>
            </li>
          ))}
        </ul>
      )}
      {afficherChargement ? (
        <ul className="meeting-list" aria-label={t('library.loading.aria')}>
          {[0, 1, 2, 3].map((item) => (
            <li key={item} className="meeting-row skeleton-row" aria-hidden="true">
              <Skeleton w="60%" h={15} />
              <Skeleton w="90%" h={13} />
              <Skeleton w={72} h={22} radius={999} />
            </li>
          ))}
        </ul>
      )
        : echecChargement ? (
          <EtatEchec onRetry={reessayer} focusRetry={apresReprise}>{t('library.loadFailed')}</EtatEchec>
        )
        : count === 0 && fichierAnnules.length > 0 ? null
        : count === 0 ? (
          // NN/g : un état vide doit dire ce qui POURRAIT s'afficher et donner
          // un chemin d'action. Deux cas distincts, deux issues différentes.
          filtresActifs ? (
            <EmptyState icon="search" title={t('library.empty.filtered.title')}
              action={<Button variant="primary" onClick={reinitialiser}>{t('library.empty.filtered.action')}</Button>}>
              {t('library.empty.filtered.detail')}
            </EmptyState>
          ) : (
            <EmptyState icon="folder" title={t('library.empty.first.title')}
              action={onTranscrire && <Button variant="primary" onClick={onTranscrire}>{t('library.empty.first.action')}</Button>}>
              {t('library.empty.first.detail')}
            </EmptyState>
          )
        )
        : (
        <ul className="meeting-list">
          {groupes.flatMap((groupe) => [
            groupe.titre && groupe.lignes.length > 0 && (
              <li key={groupe.titre} className="library-periode" role="presentation"><h2>{t(groupe.titre)}</h2></li>
            ),
            ...groupe.lignes.map(({ meeting, redaction, relance }) => {
            const portee = porteeDocument(meeting.retenu.project_id)
            const menuOuvert = actionMenu === meeting.cle
            return (
              <LigneReunion key={meeting.cle} reunion={meeting} portee={viewScope}
                           projets={projects} lectureSeule={lectureSeule} menuOuvert={menuOuvert}
                           panneauOuvert={redactionPour === meeting.cle}
                           relance={relance} redaction={redaction}
                           ouvrir={() => choisir(meeting.cle)}
                           basculerRedaction={() => {
                             setActionMenu(null)
                             setRedactionPour((precedent) => precedent === meeting.cle ? null : meeting.cle)
                           }}
                           fermerRedaction={() => setRedactionPour(null)}
                           basculerMenu={() => { setRedactionPour(null); setActionMenu(menuOuvert ? null : meeting.cle) }}
                           fermerMenu={() => setActionMenu(null)}
                           classer={(projet) => { void move(meeting.cle, projet, portee) }}
                           archiver={(titre) => { void remove(meeting.cle, titre, portee) }} />
            )
            }),
          ])}
        </ul>
      )}
    </section>
  )
}
