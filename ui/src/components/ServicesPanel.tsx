import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Icon } from './Icon'
import { createPortal } from 'react-dom'
import { getConfig, getServices, setServices, type AppConfig, type ChoixServices, type MoteurTranscription, type ServicesCompte } from '../api'
import { phraseDErreur } from '../lib/erreurs'
import { estEnLigne, estPret, fournisseursConnus, LIBELLES, libelleAvecLieu } from '../lib/fournisseurs'
import { useLang } from '../lib/langContext'
import { annoncerServices, nomModeleCompteRenduOvh } from '../lib/servicesCompte'
import { useSession } from './AuthGate'

export function ServicesPanel() {
  const { t, lang } = useLang()
  const [lecture, setLecture] = useState<{ services: ServicesCompte; config: AppConfig } | null>(null)
  const [erreur, setErreur] = useState('')
  const [enCours, setEnCours] = useState(false)
  const [enregistre, setEnregistre] = useState(false)
  const [confirmation, setConfirmation] = useState<{
    choix: Partial<ChoixServices>; champ: 'transcription' | 'assistant'; fournisseur: string
  } | null>(null)
  const declencheur = useRef<HTMLSelectElement>(null)
  const annuler = useRef<HTMLButtonElement>(null)
  const accepter = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    let active = true
    Promise.all([getServices(), getConfig()]).then(([services, config]) => {
      if (active) setLecture({ services, config })
    }).catch((exc) => {
      if (active) setErreur(phraseDErreur(t, lang, exc, t('repli.reglageCharger')))
    })
    return () => { active = false }
  }, [lang, t])

  const services = lecture?.services
  const fournisseurs = lecture ? fournisseursConnus(lecture.config) : []
  const modeles = lecture?.config.llm_models
  const modeleLocal = fournisseurs.some((f) => f.id === 'mlx' && f.lieu === 'local')
    ? modeles?.inkling ? 'Inkling' : modeles?.mlx : undefined
  const nomModeleOvh = nomModeleCompteRenduOvh(lecture?.config.ovh_compte_rendu?.modele)

  useEffect(() => {
    if (confirmation) {
      annuler.current?.focus()
    } else if (!enCours) {
      declencheur.current?.focus()
      declencheur.current = null
    }
  }, [confirmation, enCours])

  async function enregistrer(choix: Partial<ChoixServices>) {
    setEnCours(true)
    setErreur('')
    setEnregistre(false)
    try {
      const resultat = await setServices(choix)
      setLecture((precedent) => precedent && { ...precedent, services: resultat })
      annoncerServices()
      setEnregistre(true)
    } catch (exc) {
      setErreur(phraseDErreur(t, lang, exc, t('repli.reglageEnregistrer')))
    } finally {
      setEnCours(false)
    }
  }

  function changer<K extends keyof ChoixServices>(champ: K, valeur: ChoixServices[K], selecteur: HTMLSelectElement) {
    if (enCours || confirmation || services?.[champ] === valeur) return
    const choix = { [champ]: valeur }
    if ((champ === 'assistant' && valeur !== 'local') || (champ === 'transcription' && valeur === 'mistral')) {
      const disponible = champ === 'assistant'
        ? fournisseurs.some((f) => f.id === valeur && estPret(f) && estEnLigne(f))
        : services?.mistral_transcription_pret
      if (!disponible) return
      declencheur.current = selecteur
      setErreur('')
      setEnregistre(false)
      setConfirmation({ choix, champ, fournisseur: LIBELLES[valeur] ? t(LIBELLES[valeur]) : valeur })
      return
    }
    declencheur.current = selecteur
    void enregistrer(choix)
  }

  function clavierConfirmation(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === 'Escape') {
      e.preventDefault()
      setConfirmation(null)
    } else if (e.key === 'Tab' && e.shiftKey && document.activeElement === annuler.current) {
      e.preventDefault()
      accepter.current?.focus()
    } else if (e.key === 'Tab' && !e.shiftKey && document.activeElement === accepter.current) {
      e.preventDefault()
      annuler.current?.focus()
    }
  }

  return (
    <section className="accounts-panel services-panel" aria-labelledby="services-title">
      <h2 id="services-title">{t('services.title')}</h2>
      {services && (
        <div className="accounts-panel" inert={confirmation !== null}>
          <label className="field">{t('services.transcribe.title')}
            <select className="option-select" disabled={enCours} value={services.transcription}
                    onChange={(e) => changer('transcription', e.target.value as MoteurTranscription, e.currentTarget)}>
              <option value="whisper">Whisper</option>
              <option value="cohere">Cohere</option>
              <option value="mistral" disabled={!services.mistral_transcription_pret}>{t('services.transcribe.mistral')}</option>
            </select>
            <small className="field-note">{t(services.transcription === 'cohere' ? 'services.transcribe.cohereDetail' : 'services.transcribe.detail')}</small>
          </label>
          <label className="field">{t('services.report.title')}
            <select className="option-select" disabled={enCours} value={services.compte_rendu}
                    onChange={(e) => changer('compte_rendu', e.target.value, e.currentTarget)}>
              {fournisseurs.map((f) => (
                <option key={f.id} value={f.id} disabled={!estPret(f)}>
                  {f.id === 'mlx' && f.lieu === 'local' ? t('services.onDevice') : libelleAvecLieu(f.id, f.lieu, t)}
                </option>
              ))}
            </select>
            <small className="field-note">{t('services.report.detail')}</small>
          </label>
          {(modeleLocal || nomModeleOvh) && (
            <details className="services-details-techniques">
              <summary>{t('services.technicalDetails')}</summary>
              {modeleLocal && <p>{t('services.report.modelLine', {
                libelle: t('services.report.localModel'), modele: modeleLocal,
              })}</p>}
              {nomModeleOvh && <p>{t('services.report.onlineModelLine', {
                libelle: t('services.report.onlineModel'), service: t(LIBELLES.ovh), modele: nomModeleOvh,
              })}</p>}
            </details>
          )}
          <label className="field">{t('services.assistant.title')}
            <select className="option-select" disabled={enCours}
                    value={fournisseurs.some((f) => f.id === services.assistant && estEnLigne(f)) ? services.assistant : 'local'}
                    onChange={(e) => changer('assistant', e.target.value, e.currentTarget)}>
              <option value="local">{t('services.onDevice')}</option>
              {fournisseurs.filter(estEnLigne).map((f) => (
                <option key={f.id} value={f.id} disabled={!estPret(f)}>{libelleAvecLieu(f.id, f.lieu, t)}</option>
              ))}
            </select>
            <small className="field-note">{t('services.assistant.detail')}</small>
          </label>
        </div>
      )}
      {confirmation && (
        <div className="devices-secret" role="alertdialog" aria-labelledby="services-confirm-title"
             aria-describedby="services-confirm-detail" onKeyDown={clavierConfirmation}>
          <h3 id="services-confirm-title">{t('services.confirm.title', { fournisseur: confirmation.fournisseur })}</h3>
          <p id="services-confirm-detail">
            {t(confirmation.champ === 'transcription' ? 'services.transcribe.detail' : 'services.assistant.detail')}
          </p>
          <div className="dialog-actions">
            <button type="button" className="btn" ref={annuler} onClick={() => setConfirmation(null)}>
              {t('common.cancel')}
            </button>
            <button type="button" className="btn accent" ref={accepter} onClick={() => {
              setConfirmation(null)
              void enregistrer(confirmation.choix)
            }}>
              {t('services.confirm.enable')}
            </button>
          </div>
        </div>
      )}
      {!services && !erreur && <p className="muted" role="status">{t('services.loading')}</p>}
      {erreur && <p role="alert" className="auth-error">{erreur}</p>}
      {enregistre && <p role="status">{t('services.saved')}</p>}
    </section>
  )
}

export function BoutonServices() {
  const { t } = useLang()
  const session = useSession()
  const [ouvert, setOuvert] = useState(false)
  const fermeture = useRef<HTMLButtonElement>(null)
  const bouton = useRef<HTMLButtonElement>(null)
  function fermer() {
    setOuvert(false)
    bouton.current?.focus()
  }
  useEffect(() => {
    if (ouvert) fermeture.current?.focus()
  }, [ouvert])
  if (!session?.utilisateur) return null
  return (
    <>
      <button ref={bouton} type="button" className="chip auth-logout" onClick={() => setOuvert(true)}>
        <Icon name="online" /> {t('services.title')}
      </button>
      {ouvert && createPortal(
        <div className="accounts-overlay" role="dialog" aria-modal="true" aria-labelledby="services-title"
             onKeyDown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented) fermer() }}>
          <div className="accounts-dialog">
            <button type="button" ref={fermeture} className="chip accounts-close" onClick={fermer}>
              {t('privacy.close')}
            </button>
            <ServicesPanel />
          </div>
        </div>,
        document.body,
      )}
    </>
  )
}
