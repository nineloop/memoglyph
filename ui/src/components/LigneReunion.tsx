import { useEffect, useId, useRef, useState } from 'react'
import type { Project } from '../api'
import { getTranscript, porteeDocument } from '../api'
import { formaterJour, partiesDuJour } from '../lib/dates'
import { pluralKey } from '../lib/i18n'
import { useLang } from '../lib/langContext'
import { libelleProjet } from '../lib/libelleProjet'
import { displayMeetingTitle, secondesReunion, voixARefaire, type Reunion } from '../lib/meetings'
import type { RelanceVoix } from '../lib/useRelanceVoix'
import { ecrireUrl } from '../lib/urlState'
import { Icon } from './Icon'
import { RegenererCompteRendu } from './RegenererCompteRendu'

type Props = {
  reunion: Reunion
  portee: string
  projets: Project[]
  lectureSeule: boolean
  menuOuvert: boolean
  panneauOuvert: boolean
  relance: RelanceVoix
  redaction?: 'en_attente' | 'en_cours'
  ouvrir: () => void
  basculerRedaction: () => void
  fermerRedaction: () => void
  basculerMenu: () => void
  fermerMenu: () => void
  classer: (projet: string) => void
  archiver: (titre: string) => void
}

export function LigneReunion({
  reunion, portee, projets, lectureSeule, menuOuvert, panneauOuvert, relance, redaction,
  ouvrir, basculerRedaction, fermerRedaction, basculerMenu, fermerMenu, classer, archiver,
}: Props) {
  const { t, lang } = useLang()
  const idMenu = useId()
  const idDate = useId()
  const idDuree = useId()
  const idVoix = useId()
  const idMarques = useId()
  const idPanneau = useId()
  const boutonMenu = useRef<HTMLButtonElement>(null)
  const boutonRedaction = useRef<HTMLButtonElement>(null)
  const panneauRedaction = useRef<HTMLDivElement>(null)
  const lienReunion = useRef<HTMLAnchorElement>(null)
  const titre = displayMeetingTitle(reunion.titre, reunion.source)
  const date = formaterJour(reunion.date, lang)
  const parties = partiesDuJour(reunion.date, lang)
  const afficherAnnee = parties && parties.annee !== new Date().getFullYear()
  const menu = t('library.actions.aria', { titre })
  const voix = reunion.nSpeakers ?? 0
  const secondes = secondesReunion(reunion.duree)
  const minutes = secondes === null ? 0 : Math.round(secondes / 60)
  const duree = secondes === null ? reunion.duree || '—' : secondes < 60
    ? t(pluralKey('library.duration.seconds', secondes, lang), { n: secondes })
    : t(pluralKey('library.duration.minutes', minutes, lang), { n: minutes })
  const nbPoints = Math.min(voix, 5)
  const etatVoix = relance.attente
  const aUnCompteRendu = reunion.comptesRendus.length > 0
  const ultra = reunion.sensibilite === 'ultra_confidential'
  const citationsAVerifier = reunion.citationsAVerifier ?? 0
  const aDesMarques = reunion.compteRenduAEchoue || ultra || citationsAVerifier > 0
  const regenerer = aUnCompteRendu || reunion.compteRenduAEchoue
  const description = [idDate, idDuree, voix > 0 && idVoix, aDesMarques && idMarques].filter(Boolean).join(' ')
  const nomTranscript = reunion.retenu.name
  const porteeTranscript = porteeDocument(reunion.retenu.project_id)
  const [sansHorodatage, setSansHorodatage] = useState(false)

  useEffect(() => {
    if (!panneauOuvert) return
    let courant = true
    getTranscript(nomTranscript, porteeTranscript).then((document) => {
      const pipeline = document.meta?.pipeline as { stt?: { timestamps?: boolean } } | undefined
      if (courant) setSansHorodatage(pipeline?.stt?.timestamps === false)
    }).catch(() => { /* Le serveur vérifie encore le transcript au lancement. */ })
    return () => { courant = false }
  }, [panneauOuvert, nomTranscript, porteeTranscript])

  return (
    <li className={`meeting-row meeting-row--document ${menuOuvert || panneauOuvert ? 'menu-open' : ''}`}>
      <div className="meeting-row-date">
        <span className="sr-only" id={idDate}>{t('library.row.date.aria')} <span>{date ?? t('common.unknownDate')}</span></span>
        {date && parties ? (
          <time dateTime={reunion.date.slice(0, 10)} aria-hidden="true">
            <strong>{parties.jour}</strong><span>{parties.mois}</span>
            {afficherAnnee && <span>{parties.annee}</span>}
          </time>
        ) : <span aria-hidden="true">—</span>}
      </div>
      <div className="meeting-row-content">
        <a className="meeting-title" ref={lienReunion} href={ecrireUrl({ vue: 'library', projet: portee, reunion: reunion.cle })}
           aria-label={t('library.open.aria', { titre })} aria-describedby={description}
           onClick={(event) => {
             if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return
             event.preventDefault()
             ouvrir()
           }}>{titre}</a>
        <div className="meeting-row-meta">
          <span id={idDuree}><span className="sr-only">{t('library.row.duration.aria')}</span>{' '}{duree}</span>
          {voix > 0 && (
            <span className="meeting-row-voices">
              <span className="meeting-voice-points" aria-hidden="true">
                {Array.from({ length: nbPoints }, (_, i) => <i key={i} />)}
              </span>
              <span id={idVoix}>{t(pluralKey('library.voices', voix, lang), { n: voix })}</span>
            </span>
          )}
          {(portee === 'all' || portee === 'shared') && (
            <span className="meeting-project"><Icon name="folder" /> {libelleProjet(reunion.projet || t('common.unclassified'), t)}</span>
          )}
          {redaction ? (
            <span role="status" className="meeting-row-progress">
              <Icon name={redaction === 'en_cours' ? 'processing' : 'clock'}
                    className={redaction === 'en_cours' ? 'indicateur-rotation' : ''} />
              {t(redaction === 'en_cours' ? 'library.report.running' : 'library.report.waiting')}
            </span>
          ) : lectureSeule && <span>{t(aUnCompteRendu ? 'library.report.with' : 'library.report.without')}</span>}
        </div>
        {aDesMarques && (
          <div className="meeting-row-marks" id={idMarques}>
            {reunion.compteRenduAEchoue && (
              <span className="meeting-mark meeting-mark--failed"><Icon name="error" />{t('library.report.retry')}</span>
            )}
            {ultra && (
              <span className="meeting-mark meeting-mark--private"><Icon name="privacy" />{t('sensitivity.ultra_confidential')}</span>
            )}
            {citationsAVerifier > 0 && (
              <span className="meeting-mark meeting-mark--check"><Icon name="to-check" />{t('library.row.citationsToCheck', { n: citationsAVerifier })}</span>
            )}
          </div>
        )}
        {voixARefaire(reunion) && (
          <div className="meeting-row-voice-action">
            <span className={`meeting-voices-redo ${etatVoix ? 'meeting-row-progress' : ''}`} role="status">
              <Icon name={etatVoix === 'en_cours' ? 'processing' : etatVoix === 'en_attente' ? 'clock' : 'voices'}
                    className={etatVoix === 'en_cours' ? 'indicateur-rotation' : ''} />
              {t(etatVoix === 'en_cours' ? 'meeting.voices.running' : etatVoix === 'en_attente'
                ? 'meeting.voices.waiting' : 'meeting.voices.redo')}
            </span>
            {!lectureSeule && relance.lancer && (
              <button type="button" className="meeting-voice-retry" onClick={() => {
                relance.lancer?.()
                lienReunion.current?.focus()
              }}>
                {t('meeting.voices.retryList')}
              </button>
            )}
          </div>
        )}
      </div>

      {!lectureSeule && (
        <div className="meeting-actions" onKeyDown={(event) => {
          if (event.key !== 'Escape') return
          if (menuOuvert) {
            fermerMenu()
            boutonMenu.current?.focus()
          } else if (panneauOuvert) {
            fermerRedaction()
            boutonRedaction.current?.focus()
          }
        }}>
          {reunion.transcripts.length > 0 && (!redaction || panneauOuvert) && (
            <button type="button" className={`btn meeting-report-action ${regenerer ? '' : 'accent'}`}
                    ref={boutonRedaction} aria-expanded={panneauOuvert}
                    aria-controls={panneauOuvert ? idPanneau : undefined} onClick={basculerRedaction}>
              <Icon name={regenerer ? 'refresh' : 'write'} />
              {t(regenerer ? 'library.report.regenerate' : 'library.report.write')}
            </button>
          )}
          {panneauOuvert && (
            <div id={idPanneau} className="meeting-report-panel" ref={panneauRedaction}>
              <RegenererCompteRendu name={nomTranscript} documentScope={porteeTranscript}
                ultra={ultra} redaction={!regenerer}
                typeProjet={projets.find((projet) => projet.id === reunion.retenu.project_id)?.genre}
                contexteCompteRenduDepasse={reunion.contexteCompteRenduDepasse}
                sansHorodatage={sansHorodatage}
                depuisListe={{
                  titre,
                  rapportActuel: reunion.comptesRendus[0]?.name,
                  fermer: () => { fermerRedaction(); boutonRedaction.current?.focus() },
                  terminer: () => {
                    if (panneauRedaction.current?.contains(document.activeElement)) boutonRedaction.current?.focus()
                    fermerRedaction()
                  },
                }} />
            </div>
          )}
          <button type="button" className="icon-action" ref={boutonMenu} aria-label={menu}
                  aria-expanded={menuOuvert} aria-controls={menuOuvert ? idMenu : undefined}
                  onClick={(event) => { event.stopPropagation(); basculerMenu() }}>
            <Icon name="more" />
          </button>
          {menuOuvert && (
            <div id={idMenu} className="meeting-action-menu" role="group" aria-label={menu}
                 onClick={(event) => event.stopPropagation()}>
              {projets.some((projet) => projet.id) && (
                <label>
                  <span>{t('library.menu.projectLabel')}</span>
                  <select className="mini-select" aria-label={t('library.menu.classify.aria', { titre })}
                          value={reunion.retenu.project_id ?? ''} onChange={(event) => classer(event.target.value)}>
                    {projets.filter((projet) => projet.id).map((projet) => (
                      <option key={projet.id!} value={projet.id!}>{libelleProjet(projet.name, t, projet.kind)}</option>
                    ))}
                  </select>
                </label>
              )}
              <button type="button" className="menu-danger" onClick={() => archiver(titre)}>
                <Icon name="archive" /> {t('library.menu.archive')}
              </button>
            </div>
          )}
        </div>
      )}
      {relance.erreurDepot && <p className="error banner meeting-row-error" role="alert">{relance.erreurDepot}</p>}
    </li>
  )
}
