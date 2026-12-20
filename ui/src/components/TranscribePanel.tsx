import { useEffect, useMemo, useRef, useState } from 'react'
import { phraseDErreur } from '../lib/erreurs'
import type { AppConfig, DoublonTermine, ListeTraitements, MoteurTranscription, Project } from '../api'
import { AnnulationError, DoublonError, EnvoiRefuseError, ErreurHttp, ModeleGratuitError, annulerTraitement, deciderEnvoi, downloadUrl, getReglagesTraitement, relancerTraitement, retenirReglagesTranscription, streamJob, submitTranscribe } from '../api'
import { CODE_ANNULE } from '../lib/traitements'
import { libelleProjet } from '../lib/libelleProjet'
import { documentBody, dureeCourte, isAtBottom, validateMediaFile } from '../lib/transcription'
import type { MediaProblem } from '../lib/transcription'
import { Icon } from './Icon'
import { RangerDans } from './RangerDans'
import { Button } from '../design/primitives'
import { sensibiliteApplicable, sensibiliteRetenable } from '../lib/reglagesTraitement'
import { MarkdownView } from './MarkdownView'
import { useCloudUltra } from '../lib/cloudUltra'
import { useServicesCompte } from '../lib/servicesCompte'
import { useLang } from '../lib/langContext'
import { useConfirmer } from '../design/Confirmation'
import { traduireEtape } from '../lib/i18n'
import type { EtapeJob, Lang, Traduire } from '../lib/i18n'
import type { MessageKey } from '../lib/messages'
import { cleSelonFaits, sensitivityLabelKey } from '../lib/messages'

type Props = {
  config: AppConfig
  onCompleted: () => void
  /** Les projets du compte : « Ranger dans » n'y propose jamais un projet reçu en lecture seule. */
  projects?: Project[]
  destinationProjectId?: string
  onChooseDestination?: (id: string) => void
  onCreateDestination?: (nom: string) => Promise<Project>
  /** Vrai quand la destination vient de la mémoire (« dernier projet utilisé »). */
  destinationSuggested?: boolean
  onViewMeeting?: (documentName: string, projectId: string) => void
  /** Après un envoi accepté : le parent relève la liste des traitements tout de suite. */
  onSubmitted?: (jobId: string) => void
  /** « Suivre » : ouvre le panneau des traitements. */
  onSuivre?: () => void
  /** Les traitements du compte, pour dire « en attente » quand le créneau est occupé. */
  traitements?: ListeTraitements | null
}

type JobResult = { name: string; content: string; destinationProjectId: string }
type EnvoiAConfirmer = DoublonTermine & { destinationProjectId: string }
type TimelineStatus = 'pending' | 'current' | 'done' | 'error'

type TimelineItem = {
  id: 'prepare' | 'stt' | 'diarize' | 'archive'
  label: string
  detail: string
  start: number
  end: number
}

/** La VALEUR envoyée au backend est fixe ; seul son libellé est traduit. */
const LANGUAGE_OPTIONS: { value: string; key: MessageKey }[] = [
  { value: '', key: 'spoken.auto' },
  { value: 'fr', key: 'spoken.fr' },
  { value: 'en', key: 'spoken.en' },
  { value: 'es', key: 'spoken.es' },
  { value: 'de', key: 'spoken.de' },
  { value: 'it', key: 'spoken.it' },
  { value: '__other__', key: 'spoken.other' },
]

function formatFileSize(t: Traduire, size: number): string {
  if (size >= 1_000_000_000) return t('size.gb', { valeur: (size / 1_000_000_000).toFixed(1) })
  if (size >= 1_000_000) return t('size.mb', { valeur: (size / 1_000_000).toFixed(1) })
  return t('size.kb', { valeur: Math.max(1, Math.round(size / 1_000)) })
}

/**
 * Rendu d'un VERDICT de validation. Le `switch` est exhaustif : ajouter un
 * motif dans `MediaProblem` sans le traduire devient une erreur `tsc`.
 */
/**
 * La ligne d'état du traitement, gardée sous forme NON TRADUITE.
 *
 * Elle était stockée en `string`, traduite au moment où on la posait. Changer
 * de langue pendant un traitement laissait donc la ligne figée dans l'ancienne
 * — et à la fin, un « Terminé » d'une langue sous un titre de l'autre. On garde
 * la clé ou le code, et la traduction se fait au RENDU.
 */
type LigneEtat =
  | { source: 'ui'; cle: MessageKey }
  | { source: 'job'; etape: EtapeJob }

function rendreLigne(t: Traduire, lang: Lang, ligne: LigneEtat | null): string {
  if (!ligne) return ''
  return ligne.source === 'ui' ? t(ligne.cle) : traduireEtape(lang, ligne.etape)
}

function messageMedia(t: Traduire, probleme: MediaProblem): string {
  switch (probleme.code) {
    case 'badExtension': return t('media.badExtension', { extension: probleme.extension })
    case 'noExtension': return t('media.noExtension')
    case 'empty': return t('media.empty')
    case 'tooLarge': return t('media.tooLarge', { limite: probleme.limite })
  }
}

function timelineItems(
  t: Traduire,
  o: {
    sttDetail: string
    diarizeDetail: string
  },
): TimelineItem[] {
  return [
    { id: 'prepare', label: t('timeline.prepare'), detail: t('timeline.prepare.detail'), start: 0, end: 0.10 },
    { id: 'stt', label: t('timeline.stt'), detail: o.sttDetail, start: 0.10, end: 0.50 },
    { id: 'diarize', label: t('timeline.diarize'), detail: o.diarizeDetail, start: 0.50, end: 0.65 },
    { id: 'archive', label: t('timeline.archive'), detail: t('timeline.archive.detail'), start: 0.76, end: 1 },
  ]
}

function timelineStatus(
  item: TimelineItem,
  progress: number,
  started: boolean,
  complete: boolean,
  failed: boolean,
): TimelineStatus {
  if (complete) return 'done'
  if (!started) return 'pending'
  if (progress >= item.end) return 'done'
  if (progress >= item.start || item.id === 'prepare') return failed ? 'error' : 'current'
  return 'pending'
}

const FOCALISABLES = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])'

export function TranscribePanel({
  config,
  onCompleted,
  projects = [],
  destinationProjectId = config.default_project_id,
  onChooseDestination = () => {},
  onCreateDestination,
  destinationSuggested = false,
  onSubmitted,
  onSuivre,
  traitements = null,
  onViewMeeting,
}: Props) {
  const { t, lang } = useLang()
  const confirmer = useConfirmer()
  const [file, setFile] = useState<File | null>(null)
  const [fileProblem, setFileProblem] = useState<MediaProblem | null>(null)
  // Ce que la PERSONNE a déjà réglé : les réglages du compte, qui arrivent après l'ouverture, ne l'écrasent pas.
  const touche = useRef({ langue: false, sensibilite: false })
  // La sensibilité retenue par le compte qui s'applique (plus stricte que le défaut) : dite en une ligne tant que la personne n'a pas choisi.
  const [sensibiliteRetenue, setSensibiliteRetenue] = useState('')
  const [languageChoice, setLanguageChoice] = useState('')
  const [language, setLanguage] = useState('')
  const [timestamps, setTimestamps] = useState(true)
  // Sensibilité du document, choisie par l'utilisateur. Vocabulaire et défaut
  // PILOTÉS par le backend. Un document ultra-confidentiel ne part vers aucun
  // fournisseur en ligne, sauf accord du propriétaire (panneau Confidentialité).
  const sensitivityLevels = config.sensitivity_levels || ['standard']
  const [sensitivity, setSensitivity] = useState(
    config.default_sensitivity || 'standard',
  )
  const cloudUltra = useCloudUltra()
  const ultraCloudAutorise = sensitivity === 'ultra_confidential' && cloudUltra
  const ultra = sensitivity === 'ultra_confidential' && !cloudUltra
  const service = useServicesCompte(destinationProjectId, sensitivity)
  const moteurParDefaut = config.default_engine === 'cohere' ? 'cohere' : 'whisper'
  const moteurTranscription = service?.transcription_effective ?? moteurParDefaut
  const transcriptionEnLigne = moteurTranscription === 'mistral'

  // `running` : un traitement se déroule dans ce panneau (frise, progression). `envoi` : un envoi est en cours,
  // le formulaire est verrouillé le temps qu'il soit ACCEPTÉ ; ensuite il reste prêt pour un autre envoi.
  const [running, setRunning] = useState(false)
  const [envoi, setEnvoi] = useState(false)
  const [progress, setProgress] = useState(0)
  const [moteurSuivi, setMoteurSuivi] = useState<MoteurTranscription | null>(null)
  const [repliCohere, setRepliCohere] = useState<
    'step.transcription.cohereUnavailable' | 'step.transcription.cohereUnsupportedLanguage' | null
  >(null)
  const [ligne, setLigne] = useState<LigneEtat | null>(null)
  const [error, setError] = useState('')
  // Un envoi REFUSÉ pendant qu'un autre traitement est suivi : l'alerte se dit sans toucher à la frise du traitement suivi.
  const [erreurEnvoi, setErreurEnvoi] = useState('')
  // Le traitement suivi a été ANNULÉ (avant d'avoir commencé) : la frise s'arrête, sans style d'erreur.
  const [annule, setAnnule] = useState(false)
  const [confirmation, setConfirmation] = useState<{ jobId: string; projet: string } | null>(null)
  // Le fichier est déjà en attente ou en cours pour ce compte (409) : nommé, sans texte brut.
  const [doublon, setDoublon] = useState<{ jobId: string; titre: string } | null>(null)
  const [doublonTermine, setDoublonTermine] = useState<EnvoiAConfirmer | null>(null)
  const noticeDoublonTermine = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (doublonTermine) noticeDoublonTermine.current?.scrollIntoView?.({ block: 'center' })
  }, [doublonTermine])
  // Un envoi refusé AVANT le démarrage (plus de place, nuage refusé, modèle gratuit...) : rien n'a démarré, ce n'est pas un traitement interrompu.
  const [refus, setRefus] = useState<{ titre?: string; texte: string; autreFichier?: boolean } | null>(null)
  const [result, setResult] = useState<JobResult | null>(null)
  const [partial, setPartial] = useState('')
  const [dragOver, setDragOver] = useState(false)
  const [warnings, setWarnings] = useState<string[]>([])
  // Sur petit écran, les réglages s'ouvrent en fenêtre : dialogue modal seulement tant qu'il est ouvert (un dialogue modal
  // toujours présent désactiverait le menu des réglages du compte), focus piégé, Échap, retour du focus au bouton d'ouverture.
  const [reglagesOuverts, setReglagesOuverts] = useState(false)
  const declencheurReglages = useRef<HTMLButtonElement>(null)
  const panneauReglages = useRef<HTMLElement>(null)
  // Annuler le traitement suivi tant qu'il attend sa place : UNE confirmation ; le flux du traitement dit ensuite « annulé ».
  const [annulation, setAnnulation] = useState(false)
  const [annulationRefusee, setAnnulationRefusee] = useState('')
  const inputRef = useRef<HTMLInputElement>(null)
  const liveRef = useRef<HTMLPreElement>(null)
  const stick = useRef(true)
  const stopStream = useRef<(() => void) | null>(null)

  useEffect(() => () => stopStream.current?.(), [])

  useEffect(() => {
    if (reglagesOuverts) panneauReglages.current?.querySelector<HTMLElement>(FOCALISABLES)?.focus()
  }, [reglagesOuverts])
  const fermerReglages = () => {
    setReglagesOuverts(false)
    declencheurReglages.current?.focus()
  }
  const surClavierReglages = (e: React.KeyboardEvent) => {
    if (!reglagesOuverts) return
    if (e.key === 'Escape') { e.stopPropagation(); fermerReglages(); return }
    if (e.key !== 'Tab') return
    const elements = [...(panneauReglages.current?.querySelectorAll<HTMLElement>(FOCALISABLES) ?? [])].filter((x) => x.offsetParent !== null || x === document.activeElement)
    const liste = elements.length > 0 ? elements : [...(panneauReglages.current?.querySelectorAll<HTMLElement>(FOCALISABLES) ?? [])]
    if (liste.length === 0) return
    const premier = liste[0]
    const dernier = liste[liste.length - 1]
    if (e.shiftKey && document.activeElement === premier) { e.preventDefault(); dernier.focus() }
    else if (!e.shiftKey && document.activeElement === dernier) { e.preventDefault(); premier.focus() }
  }

  useEffect(() => {
    const el = liveRef.current
    if (el && stick.current) el.scrollTop = el.scrollHeight
  }, [partial])

  const acceptedFormats = useMemo(
    () => config.supported_extensions.join(', '),
    [config.supported_extensions],
  )
  // Les réglages du compte arrivent après l'ouverture. Garder les choix déjà faits à l'écran.
  useEffect(() => {
    let courant = true
    getReglagesTraitement().then(({ reglages }) => {
      if (!courant || !reglages) return
      if (!touche.current.sensibilite) {
        const applique = sensibiliteApplicable(reglages.sensibilite, config)
        setSensitivity(applique)
        setSensibiliteRetenue(sensibiliteRetenable(reglages.sensibilite ?? '', config) ? applique : '')
      }
      if (!touche.current.langue && reglages.langue) {
        setLanguageChoice(LANGUAGE_OPTIONS.some((o) => o.value === reglages.langue) ? reglages.langue : '__other__')
        setLanguage(reglages.langue)
      }
    }).catch(() => { /* illisibles : les valeurs de départ */ })
    return () => { courant = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- une seule lecture, à l'ouverture
  }, [])

  const [retenu, setRetenu] = useState<'' | 'ok' | 'echec'>('')
  async function retenir() {
    setRetenu('')
    const code = language.trim().toLowerCase()
    const langueValide = code.length <= 12 && /^[a-z]{2,3}(-[a-z0-9]{2,8})?$/.test(code) ? code : ''
    const sensibilite = sensibiliteRetenable(sensitivity, config)
    try {
      await retenirReglagesTranscription({
        langue: langueValide,
        ...(sensibilite ? { sensibilite } : {}),
      })
      setRetenu('ok')
    } catch {
      setRetenu('echec')
    }
  }

  const modeles = {
    whisper: config.whisper_model || 'Whisper',
    cohere: config.cohere_model || 'Cohere Transcribe 2',
    mistral: config.mistral_stt_model || 'Voxtral',
  }
  const sttNom = modeles[moteurTranscription]
  const suivi = moteurSuivi ?? moteurTranscription
  const suiviEnLigne = suivi === 'mistral'
  const modeleSuivi = modeles[suivi]
  const sttDetail = suivi === 'cohere' ? t('timeline.stt.cohere')
    : t(suiviEnLigne ? 'timeline.stt.cloud' : 'timeline.stt.local', { modele: modeleSuivi.split('/').pop() || modeleSuivi })
  const diarisationPossible = config.diarization_available
  const diarisationDetail = diarisationPossible
    ? t('diar.withPrints', { moteur: t(suiviEnLigne ? 'diar.engine.cloud' : 'diar.engine.local') })
    : t(suiviEnLigne ? 'services.transcribe.cloudVoices' : 'diar.unavailable')
  const installationVoix = config.diarization_setup
  const prerequisVoix: MessageKey[] = []
  if (installationVoix && !installationVoix.installed) prerequisVoix.push('diar.setup.package')
  if (installationVoix && !installationVoix.token_configured) prerequisVoix.push('diar.setup.token')

  const timeline = useMemo(
    () => timelineItems(t, { sttDetail, diarizeDetail: diarisationDetail }),
    [t, sttDetail, diarisationDetail],
  )
  // Le traitement suivi attend sa place (un autre calcul lourd occupe la machine) : il n'a pas commencé, donc ni
  // « envoi sécurisé » ni étape active à montrer. La liste partagée des traitements le dit.
  async function annulerLeSuivi() {
    if (!confirmation || annulation) return
    if (!await confirmer({ titre: t('traitements.cancel.titre'), phrase: t('traitements.cancel.confirm'), libelleAction: t('traitements.cancel.action'), libelleRefus: t('traitements.cancel.keep') })) return
    setAnnulation(true)
    setAnnulationRefusee('')
    try {
      await annulerTraitement(confirmation.jobId)
    } catch (caught) {
      setAnnulationRefusee(t(caught instanceof AnnulationError
        ? (caught.raison === 'impossible' ? 'traitements.cancel.impossible' : 'traitements.cancel.gone')
        : 'traitements.cancel.failed'))
    } finally {
      setAnnulation(false)
    }
  }
  const suiviCourant = confirmation && traitements?.traitements.find((x) => x.id === confirmation.jobId)
  const suiviEnAttente = Boolean(running && suiviCourant && (suiviCourant.statut === 'pending' || suiviCourant.en_attente))
  const messageAttente = suiviCourant?.position != null
    ? [t('traitements.queue.position', { n: suiviCourant.position }),
      suiviCourant.titulaire_titre && t('traitements.queue.after', { titre: suiviCourant.titulaire_titre })].filter(Boolean).join(' ')
    : t('traitements.waiting.hint')
  const started = (running || Boolean(result) || Boolean(error) || progress > 0) && !annule && !suiviEnAttente
  const repriseDuSuivi = suiviCourant?.etat_file === 'bloque' || suiviCourant?.etat_file === 'a_reprendre'
  const flowStep = running || result || error ? 3 : file ? 2 : 1

  function abandonnerEnvoiRetenu() {
    if (doublonTermine) void deciderEnvoi(doublonTermine.jobId, false).catch(() => {})
    setDoublonTermine(null)
  }

  function chooseFile(candidate: File | null) {
    if (!candidate) return
    const probleme = validateMediaFile(candidate, config.supported_extensions, config.max_upload_mb)
    setFileProblem(probleme)
    setResult(null)
    setError('')
    setErreurEnvoi('')
    setDoublon(null)
    abandonnerEnvoiRetenu()
    setRefus(null)
    setAnnule(false)
    // Un traitement lancé est encore SUIVI ici : choisir un autre fichier ne remet pas sa frise à zéro.
    if (!stopStream.current) {
      setPartial('')
      setProgress(0)
      setLigne(null)
      setMoteurSuivi(null)
      setRepliCohere(null)
    }
    setFile(probleme ? null : candidate)
  }

  /** « Retirer ce fichier » : ne retire que le CHOIX. Le suivi du traitement déjà lancé et sa confirmation restent. */
  function retirerFichier() {
    if (!stopStream.current && !confirmation && !running) { clearFile(); return }
    setFile(null)
    setFileProblem(null)
    setError('')
    setErreurEnvoi('')
    setDoublon(null)
    abandonnerEnvoiRetenu()
    setRefus(null)
    if (inputRef.current) inputRef.current.value = ''
  }

  function clearFile() {
    stopStream.current?.()
    stopStream.current = null
    setRunning(false)
    setConfirmation(null)
    setFile(null)
    setFileProblem(null)
    setResult(null)
    setError('')
    setErreurEnvoi('')
    setAnnule(false)
    setDoublon(null)
    abandonnerEnvoiRetenu()
    setRefus(null)
    setPartial('')
    setProgress(0)
    setLigne(null)
    setMoteurSuivi(null)
    setRepliCohere(null)
    if (inputRef.current) inputRef.current.value = ''
  }

  function suivreCalcul(jobId: string, runDestination: string) {
    stopStream.current = streamJob(jobId, {
      onProgress: (p, _m, etape) => {
        setProgress(p)
        setLigne({ source: 'job', etape })
        if (etape.code === 'step.transcription.whisper') setMoteurSuivi('whisper')
        if (etape.code === 'step.transcription.cohereUnavailable' || etape.code === 'step.transcription.cohereUnsupportedLanguage') {
          setMoteurSuivi('whisper')
          setRepliCohere(etape.code)
        }
        if (etape.code === 'step.transcription' && etape.params?.engine === 'Cohere') {
          setMoteurSuivi('cohere')
          setRepliCohere(null)
        }
        if (etape.code === 'step.upload.mistral' || etape.code === 'step.transcription.mistral.done') setMoteurSuivi('mistral')
      },
      onPartial: (text) => setPartial((previous) => (previous ? `${previous} ${text}` : text)),
      // Une etape DERIVEE a echoue sans perdre le Markdown : on l'affiche
      // plutot que de laisser croire a un traitement complet.
      onWarning: (text) => setWarnings((previous) => [...previous, text]),
      onDone: (completed) => {
        setResult({ ...completed, destinationProjectId: runDestination })
        setRunning(false)
        setProgress(1)
        setLigne({ source: 'ui', cle: 'transcribe.result.ready' })
        setPartial('')
        stopStream.current = null
        onCompleted()
      },
      onError: (streamError, etape) => {
        setRunning(false)
        stopStream.current = null
        // Annulé avant d'avoir commencé : un choix, pas une panne. La frise s'arrête, sans alerte.
        // La confirmation « Rangé dans… » ne dit plus vrai : rien n'est enregistré, l'écran redevient prêt à l'envoi.
        if (etape?.code === CODE_ANNULE) { setAnnule(true); setConfirmation(null); return }
        // Le code de l'échec se traduit. Exception nommée : un serveur plus ancien n'envoie pas de code, et le texte du serveur
        // reste alors affiché (un test l'exige) ; elle n'a pas de clé de catalogue, donc pas de ligne dans la garde du catalogue.
        setError(etape?.code ? traduireEtape(lang, etape) : streamError)
      },
    })
  }

  async function relancerLeSuivi() {
    if (!suiviCourant || annulation) return
    setAnnulation(true)
    try {
      await relancerTraitement(suiviCourant.id)
      setError('')
      setAnnule(false)
      setRunning(true)
      setLigne({ source: 'ui', cle: 'transcribe.process.init' })
      onSubmitted?.(suiviCourant.id)
      suivreCalcul(suiviCourant.id, suiviCourant.projet_id ?? destinationProjectId)
    } catch (exc) {
      const repli = t('traitements.queue.actionFailed')
      setError(exc instanceof ErreurHttp && exc.code === 'audio.too_short' ? phraseDErreur(t, lang, exc, repli) : repli)
    } finally {
      setAnnulation(false)
    }
  }

  async function run(envoiRetenu?: EnvoiAConfirmer) {
    if (!file) return
    const runDestination = envoiRetenu?.destinationProjectId ?? destinationProjectId
    // Un traitement déjà lancé reste SUIVI ici tant que le nouvel envoi n'est pas ACCEPTÉ : un refus (doublon, plus de
    // place, panne) ne doit ni couper sa frise ni effacer sa confirmation.
    const suivi = stopStream.current !== null
    setEnvoi(true)
    setError('')
    setErreurEnvoi('')
    setDoublon(null)
    setRefus(null)
    setAnnule(false)
    if (!suivi) {
      setRunning(true)
      setResult(null)
      setPartial('')
      setWarnings([])
      stick.current = true
      setProgress(0)
      setMoteurSuivi(null)
      setRepliCohere(null)
      setConfirmation(null)
      setLigne({ source: 'ui', cle: 'transcribe.upload' })
    }
    try {
      const accepte = envoiRetenu ? await deciderEnvoi(envoiRetenu.jobId, true) : await submitTranscribe(file, {
        audioSurCeMac: !transcriptionEnLigne,
        ...(!transcriptionEnLigne && moteurTranscription !== moteurParDefaut ? { engine: moteurTranscription } : {}),
        language,
        diarize: true,
        timestamps,
        destinationProjectId: runDestination,
        sensitivity,
      })
      if (typeof accepte !== 'string') {
        setDoublonTermine({ ...accepte, destinationProjectId: runDestination })
        if (!suivi) {
          setRunning(false)
          setLigne(null)
        }
        setEnvoi(false)
        return
      }
      const jobId = accepte
      setDoublonTermine(null)
      // L'envoi est ACCEPTÉ : le traitement précédent encore suivi ici est détaché (il continue côté serveur et reste
      // visible dans le panneau des traitements) ; la frise de ce panneau suit le nouvel envoi.
      stopStream.current?.()
      stopStream.current = null
      setRunning(true)
      setResult(null)
      setPartial('')
      setWarnings([])
      stick.current = true
      setProgress(0)
      setLigne({ source: 'ui', cle: 'transcribe.upload' })
      // On le dit tout de suite (où la réunion est rangée) et on offre de la suivre.
      // Le formulaire reste prêt : l'écran n'attend pas la fin du traitement.
      setEnvoi(false)
      const rangeDans = projects.find((p) => p.id === runDestination)
      setConfirmation({
        jobId,
        projet: libelleProjet(rangeDans?.name ?? config.default_project, t, rangeDans?.kind),
      })
      // Le choix est VIDÉ : le bouton « Transcrire un autre enregistrement » ne doit jamais renvoyer le même fichier
      //. Contrairement à `clearFile`, le suivi du traitement lancé n'est PAS coupé.
      setFile(null)
      setFileProblem(null)
      if (inputRef.current) inputRef.current.value = ''
      onSubmitted?.(jobId)
      suivreCalcul(jobId, runDestination)
    } catch (caught) {
      // Un modèle gratuit refuse ce document : SA phrase (traduite), jamais le texte brut ni celle de l'ultra-confidentiel.
      const dit = caught instanceof ModeleGratuitError ? t('job.step.error.freeModelRestricted') : phraseDErreur(t, lang, caught, t('repli.envoi'))
      if (caught instanceof DoublonError) setDoublon({ jobId: caught.jobId, titre: caught.titre })
      else if (caught instanceof ModeleGratuitError) setRefus({ titre: t('envoi.refus.titre'), texte: dit })
      else if (caught instanceof EnvoiRefuseError && caught.code === 'audio.too_short') setRefus({ texte: dit, autreFichier: true })
      else if (caught instanceof EnvoiRefuseError) {
        if (caught.code === 'transcribe.upload.expired') setDoublonTermine(null)
        // Un code connu donne la phrase du catalogue (dans la langue choisie) ; sans code connu, la phrase générale : jamais celle du serveur.
        const phrase = phraseDErreur(t, lang, caught, '')
        setRefus({ texte: phrase ? t('envoi.refus.detail', { detail: phrase }) : t('envoi.refus.general') })
      }
      else if (suivi) setErreurEnvoi(dit)
      else setError(dit)
      if (!suivi) setRunning(false)
      setEnvoi(false)
    }
  }

  return (
    <section className="transcribe-studio" aria-labelledby="transcribe-title">
      <header className="transcribe-hero">
        <div>
          <span className="eyebrow">{t('transcribe.eyebrow')}</span>
          <h1 id="transcribe-title">{t('transcribe.title')}</h1>
          <p>{t('transcribe.subtitle')}</p>
        </div>
        <ol className="flow-steps" aria-label={t('transcribe.flow.label')}>
          {(['transcribe.flow.file', 'transcribe.flow.options', 'transcribe.flow.processing'] as const).map((key, index) => {
            const number = index + 1
            const state = number < flowStep ? 'done' : number === flowStep ? 'current' : 'pending'
            return (
              <li key={key} className={state} aria-current={state === 'current' ? 'step' : undefined}>
                <span>{state === 'done' ? <Icon name="check" /> : number}</span>
                {t(key)}
              </li>
            )
          })}
        </ol>
      </header>

      <div className="transcribe-layout">
        {/* Zone de gauche : les réglages du traitement. Sur petit écran, ils s'ouvrent en fenêtre (dialogue modal, focus piégé, Échap). */}
        <section
          ref={panneauReglages}
          className={`studio-panel reglages-panel ${reglagesOuverts ? 'ouvert' : ''}`}
          role={reglagesOuverts ? 'dialog' : undefined}
          aria-modal={reglagesOuverts ? true : undefined}
          aria-labelledby="reglages-title"
          onKeyDown={surClavierReglages}
        >
          <div className="studio-panel-heading">
            <div><h2 id="reglages-title">{t('reglages.titre')}</h2><p>{t('transcribe.options.subtitle')}</p></div>
            <button type="button" className="icon-btn reglages-fermer" onClick={fermerReglages} aria-label={t('reglages.fermer')}>
              <Icon name="close" />
            </button>
          </div>

          <p className="muted small">
            {t(transcriptionEnLigne ? 'services.transcribe.onlineAudio' : 'transcribe.mode.localDetail')}
          </p>
          <label className="field">{t('spoken.label')}
            <select className="option-select" aria-label={t('spoken.label')} value={languageChoice}
                    onChange={(event) => {
                      const value = event.target.value
                      touche.current.langue = true
                      setLanguageChoice(value)
                      setLanguage(value === '__other__' ? '' : value)
                    }} disabled={envoi}>
              {LANGUAGE_OPTIONS.map((candidate) => (
                <option key={candidate.value} value={candidate.value}>{t(candidate.key)}</option>
              ))}
            </select>
          </label>
          {languageChoice === '__other__' && (
            <label className="field custom-language">{t('spoken.codeLabel')}
              <input type="text" value={language} placeholder={t('spoken.codePlaceholder')} maxLength={12}
                     autoCapitalize="none" spellCheck={false} disabled={envoi}
                     onChange={(event) => { touche.current.langue = true; setLanguage(event.target.value.trim().toLowerCase()) }} />
            </label>
          )}

          {/* Sensibilité du document. Petit sélecteur, sous-titré pour DIRE que
              c'est la nature du document, pas le fournisseur d'IA ; en
              ultra-confidentiel, il garde tout en local. */}
          <label className="field">{t('sensitivity.label')}
            <select className="option-select" aria-label={t('sensitivity.label')}
                    value={sensitivity} disabled={envoi}
                    onChange={(event) => { touche.current.sensibilite = true; setSensitivity(event.target.value) }}>
              {sensitivityLevels.map((niveau) => (
                <option key={niveau} value={niveau}>{t(sensitivityLabelKey(niveau))}</option>
              ))}
            </select>
            <small className="field-note">{t(!transcriptionEnLigne && ultra ? cleSelonFaits('sensitivity.hint.ultra', config.faits === true)
              : !transcriptionEnLigne && ultraCloudAutorise ? 'sensitivity.hint.ultraCloud' : 'sensitivity.hint')}</small>
            {/* Une sensibilité retenue par le compte qui s'applique : dite ici, tant que la personne ne choisit pas autre chose. */}
            {sensibiliteRetenue && sensitivity === sensibiliteRetenue && (
              <small className="field-note" role="status">
                {t('reglages.sensibiliteRetenue', { niveau: t(sensitivityLabelKey(sensibiliteRetenue)) })}
              </small>
            )}
          </label>

          <details className="expert-options">
            <summary><Icon name="settings" /> {t('transcribe.expert.title')}</summary>
            <div className="expert-content">
              <label><input type="checkbox" checked={timestamps} disabled={envoi}
                            onChange={(event) => setTimestamps(event.target.checked)} /> {t('transcribe.expert.timestamps')}</label>
              <dl className="model-facts">
                <div><dt>{t('transcribe.expert.stt')}</dt><dd>{sttNom}</dd></div>
              </dl>
            </div>
          </details>

          <div className="reglages-defaut">
            <button type="button" className="btn sm" onClick={() => void retenir()} disabled={envoi}>
              {t('reglages.retenir')}
            </button>
            {retenu === 'ok' && <span role="status" className="muted small">{t('reglages.retenus')}</span>}
            {retenu === 'echec' && <span role="alert" className="error small">{t('reglages.echec')}</span>}
          </div>
        </section>

        {/* Zone de droite : le dépôt, « Ranger dans » et « Lancer » sur une même ligne, puis le suivi. */}
        <div className="transcribe-work-column">
          <section className="studio-panel file-step" aria-labelledby="file-step-title">
            <div className="studio-panel-heading">
              <div><h2 id="file-step-title">{t('transcribe.file.title')}</h2></div>
              {/* Petit écran : le bouton qui ouvre les réglages en fenêtre (caché en bureau, où le panneau est déjà à gauche). */}
              <button type="button" ref={declencheurReglages} className="btn reglages-ouvrir" aria-expanded={reglagesOuverts}
                      onClick={() => setReglagesOuverts(true)}>
                <Icon name="settings" /> {t('reglages.titre')}
              </button>
            </div>

            <p className="muted small transcribe-mode-mobile">
              {t(transcriptionEnLigne ? 'services.transcribe.onlineAudio' : 'services.transcribe.localAudio')}
            </p>
            {!diarisationPossible && !transcriptionEnLigne && (
              <div className="warn banner" role="status">
                <Icon name="alert" />
                <div>
                  {prerequisVoix.length > 0 && <p>{prerequisVoix.map((cle) => t(cle)).join(' ')}</p>}
                  <p>{t('diar.setup.noVoices')} {t('diar.setup.transcript')} {t('diar.setup.guide', { doc: 'docs/installation.md' })}</p>
                </div>
              </div>
            )}

            <div
              className={`dropzone studio-dropzone ${dragOver ? 'over' : ''} ${file ? 'has-file' : ''}`}
              role="button"
              tabIndex={envoi ? -1 : 0}
              aria-disabled={envoi}
              aria-label={file ? t('transcribe.file.change', { nom: file.name }) : t('transcribe.file.choose')}
              onClick={() => { if (!envoi) inputRef.current?.click() }}
              onKeyDown={(event) => {
                if (!envoi && (event.key === 'Enter' || event.key === ' ')) {
                  event.preventDefault(); inputRef.current?.click()
                }
              }}
              onDragOver={(event) => { if (!envoi) { event.preventDefault(); setDragOver(true) } }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(event) => {
                event.preventDefault(); setDragOver(false)
                if (!envoi) chooseFile(event.dataTransfer.files[0] ?? null)
              }}
            >
              <input
                ref={inputRef}
                type="file"
                accept={config.supported_extensions.join(',')}
                hidden
                disabled={envoi}
                onChange={(event) => chooseFile(event.target.files?.[0] ?? null)}
              />
              <div className="drop-icon"><Icon name={file ? 'check' : 'upload'} /></div>
              {file ? (
                <>
                  <strong>{file.name}</strong>
                  <span className="file-facts">{t('transcribe.file.ready', { taille: formatFileSize(t, file.size) })}</span>
                  <span className="drop-action">{t('transcribe.file.replace')}</span>
                </>
              ) : (
                <>
                  <strong>{t('transcribe.file.drop')}</strong>
                  <span>{t('transcribe.file.browse')}</span>
                  <span className="drop-limits">
                    <span className="drop-action">{t('transcribe.file.limit', { limite: config.max_upload_mb })}</span>
                    {!!config.min_transcription_seconds && (
                      <span className="drop-action">{t('transcribe.file.minimum', { duree: dureeCourte(config.min_transcription_seconds) })}</span>
                    )}
                  </span>
                </>
              )}
            </div>
            {file && !envoi && (
              <button type="button" className="text-action file-remove" onClick={retirerFichier}>
                <Icon name="close" /> {t('transcribe.file.remove')}
              </button>
            )}
            {fileProblem && (
              <p className="error file-validation" role="alert">
                <Icon name="error" /> {messageMedia(t, fileProblem)} {t('media.acceptedFormats', { formats: acceptedFormats })}
              </p>
            )}
            {doublonTermine && (
              <div className="traitements-confirmation" ref={noticeDoublonTermine} role="status">
                <Icon name="check" />
                <span>{t('transcribe.duplicate.completed', { titre: doublonTermine.titre })}</span>
                {onViewMeeting && (
                  <button type="button" className="btn sm" disabled={envoi}
                          onClick={() => {
                            abandonnerEnvoiRetenu()
                            onViewMeeting(doublonTermine.nomDocument, doublonTermine.projectId)
                          }}>
                    {t('traitements.open')}
                  </button>
                )}
                <button type="button" className="btn sm" disabled={envoi} onClick={() => void run(doublonTermine)}>
                  {t('transcribe.duplicate.reprocess')}
                </button>
              </div>
            )}
            {/* La destination se choisit ICI, avant d'envoyer : elle ne change pas ce que la Bibliothèque consulte. */}
            <div className="ligne-envoi" data-ligne="envoi">
              {/* La barre collante recouvre la carte du fichier sur une fenêtre basse : elle redit quel fichier part. */}
              {file && <p className="envoi-fichier" title={file.name}><span>{file.name}</span></p>}
              <RangerDans projets={projects} destination={destinationProjectId}
                          surChoisir={onChooseDestination} desactive={envoi || doublonTermine !== null}
                          surCreer={onCreateDestination ?? (() => Promise.reject(new Error('no-create')))}
                          proposee={destinationSuggested} nomParDefaut={libelleProjet(config.default_project, t)} />
              {(file || confirmation) && (
                <button className="primary transcribe-submit" disabled={envoi || doublonTermine !== null}
                        onClick={() => {
                          // Sans fichier, après un envoi accepté : demander QUEL enregistrement, jamais renvoyer le même.
                          if (refus?.autreFichier || (!file && confirmation)) inputRef.current?.click()
                          else void run()
                        }}>
                  <Icon name={envoi ? 'clock' : 'upload'} />
                  {/* Pendant l'envoi : « Traitement en cours… » ; ensuite le formulaire est PRÊT et le bouton le dit
                      (un traitement tourne déjà, on peut en lancer un autre). */}
                  {envoi ? t('transcribe.submitting') : refus?.autreFichier ? t('transcribe.chooseAnother')
                    : (running || (confirmation && !file)) ? t('transcribe.submitAnother') : t('transcribe.submit')}
                </button>
              )}
            </div>

            {/* Tant qu'un envoi accepté est confirmé, même fichier vidé : la confirmation et « Transcrire un autre enregistrement » vivent ici. */}
            {(file || confirmation) && (
              <>
                {confirmation && (
                  <div className="traitements-confirmation" role="status" aria-label={t('traitements.confirm.aria')}>
                    <Icon name="check" />
                    <span>
                      {t('traitements.confirm.saved', { projet: confirmation.projet })}
                      {suiviCourant && (suiviCourant.statut === 'pending' || suiviCourant.en_attente) && <> {messageAttente}</>}
                    </span>
                    {onSuivre && <button type="button" className="btn sm" onClick={onSuivre}>{t('traitements.confirm.follow')}</button>}
                  </div>
                )}
                {warnings.length > 0 && (
                  <div className="error job-error" role="status" style={{ background: 'transparent' }}>
                    <Icon name="error" />
                    <span>
                      <strong>{t('transcribe.partialFailure')}</strong>
                      {warnings.map((w) => <span key={w}>{w}. </span>)}
                    </span>
                  </div>
                )}
                {doublon && (
                  <div className="error job-error" role="alert">
                    <Icon name="error" />
                    <span>
                      <strong>{t('transcribe.duplicate')}</strong> {t('transcribe.duplicate.existing', { titre: doublon.titre })}
                    </span>
                    {onSuivre && <button type="button" className="btn sm" onClick={onSuivre}>{t('traitements.confirm.follow')}</button>}
                  </div>
                )}
                {refus && (
                  <div className="error job-error" role="alert">
                    <Icon name="error" />
                    <span>{refus.titre && <strong>{refus.titre} </strong>}{refus.texte}</span>
                  </div>
                )}
                {error && <div className="error job-error" role="alert"><Icon name="error" /><span><strong>{t('transcribe.aborted')}</strong>{error}</span></div>}
                {erreurEnvoi && <div className="error job-error" role="alert"><Icon name="error" /><span><strong>{t('transcribe.aborted')}</strong>{erreurEnvoi}</span></div>}
              </>
            )}
          </section>

          <aside className="studio-panel process-panel" aria-labelledby="process-title">
            <div className="studio-panel-heading">
              <div><h2 id="process-title">{t('transcribe.process.title')}</h2><p>{annule ? t('traitements.cancelled.message')
                : suiviEnAttente ? messageAttente
                  : started ? rendreLigne(t, lang, ligne) || t('transcribe.process.init') : t('transcribe.process.idle')}</p></div>
            </div>
            {/* Tant qu'un traitement tourne ou attend sa place : on peut quitter la page, il continue côté serveur. */}
            {repliCohere && !(ligne?.source === 'job' && ligne.etape.code === repliCohere) && (
              <p className="muted small">{t(`job.${repliCohere}`)}</p>
            )}
            {running && <p className="muted small">{t('transcribe.process.leave')}</p>}
            {suiviEnAttente && (
              <div className="suivi-annulation">
                <button type="button" className="btn sm" disabled={annulation} onClick={() => void annulerLeSuivi()}>
                  {t('traitements.cancel')}
                </button>
                {annulationRefusee && <span role="alert" className="error small">{annulationRefusee}</span>}
              </div>
            )}

            {!running && repriseDuSuivi && (
              <div className="traitement-actions">
                {!suiviCourant?.cle_requise && <button type="button" className="btn" disabled={annulation}
                                                     onClick={() => void relancerLeSuivi()}>{t('traitements.queue.restart')}</button>}
                {onSuivre && <button type="button" className="btn" onClick={onSuivre}>{t('traitements.confirm.follow')}</button>}
              </div>
            )}

            <div className="process-progress" aria-label={t('transcribe.process.progress', { pourcent: Math.round(progress * 100) })}>
              <div className="bar"><div className="fill" style={{ width: `${Math.round(progress * 100)}%` }} /></div>
              <strong>{Math.round(progress * 100)} %</strong>
            </div>

            <ol className="job-timeline">
              {timeline.map((item) => {
                const status = timelineStatus(item, progress, started, Boolean(result), Boolean(error))
                return (
                  <li key={item.id} className={status} aria-current={status === 'current' || status === 'error' ? 'step' : undefined}>
                    <span className="timeline-marker">
                      {status === 'done' ? <Icon name="check" /> : status === 'error' ? <Icon name="error" /> : null}
                    </span>
                    <span><strong>{item.label}</strong><small>{item.detail}</small></span>
                  </li>
                )
              })}
            </ol>

            <div className={`live-result ${result ? 'ready' : partial ? 'streaming' : ''}`}>
              {result ? (
                <>
                  <div className="result-heading">
                    <span className="result-check"><Icon name="check" /></span>
                    <span><small>{t('transcribe.result.ready')}</small><strong>{result.name}</strong></span>
                  </div>
                  <div className="result-actions">
                    {onViewMeeting && (
                      <Button variant="primary" onClick={() => onViewMeeting(result.name, result.destinationProjectId)}>
                        {t('transcribe.result.view')}
                      </Button>
                    )}
                    {/* Le document vient d'être écrit DANS cette destination :
                        c'est sa portée, et non celle du projet affiché. */}
                    <a className="btn" href={downloadUrl(result.name, result.destinationProjectId)}>{t('transcribe.result.download')}</a>
                    <Button variant="ghost" onClick={clearFile}>{t('transcribe.result.again')}</Button>
                  </div>
                  <div className="result-preview"><MarkdownView content={documentBody(result.content)} /></div>
                </>
              ) : partial ? (
                <>
                  <p className="live-label"><Icon name="feather" /> {t('transcribe.preview.label')}</p>
                  <pre ref={liveRef} className="preview live"
                       onScroll={(event) => { stick.current = isAtBottom(event.currentTarget) }}>
                    {partial}<span className="caret" />
                  </pre>
                </>
              ) : (
                <div className="process-empty">
                  <Icon name="feather" />
                  <strong>{t('transcribe.preview.empty')}</strong>
                  <span>{t('transcribe.preview.truth')}</span>
                </div>
              )}
            </div>
          </aside>

          {/* Le compagnon s'explique ici, sans être piloté depuis la page. */}
          <section className="studio-panel companion-note" aria-labelledby="companion-title">
            <h2 id="companion-title">{t('transcribe.companion.title')}</h2>
            <p>{t('transcribe.companion.body')}</p>
            <p>{t('transcribe.companion.headset')}</p>
            <p className="muted small">{t('transcribe.companion.install', { readme: 'compagnon/README.md' })}</p>
          </section>
        </div>
      </div>
    </section>
  )
}
