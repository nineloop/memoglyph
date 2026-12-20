import { useEffect, useMemo, useRef, useState } from 'react'
import type { Traitement } from '../api'
import { lancerRelanceVoix, porteeDocument, relancerTraitement } from '../api'
import { phraseDErreur } from './erreurs'
import { traduireEtape } from './i18n'
import { useLang } from './langContext'
import { voixARefaire, type Reunion } from './meetings'
import type { MessageKey } from './messages'
import { etatAffiche } from './traitements'
import { useTraitementsCourants } from './traitementsContext'

export type RelanceVoix = {
  attente?: 'en_attente' | 'en_cours'
  raison?: string
  erreurDepot?: string
  terminee?: boolean
  lancer?: () => void
}

type Envoi = { traitement?: string; erreur?: unknown }

const RAISONS_INDISPONIBLES: Partial<Record<string, MessageKey>> = {
  'voices.redo.audioMissing': 'meeting.voices.missingAudio',
  'voices.redo.timestamps': 'meeting.voices.missingTimes',
  'voices.redo.setup': 'meeting.voices.missingModel',
}

function retenuDansLaFile(job: Traitement): boolean {
  const etat = etatAffiche(job)
  return etat === 'en_attente' || etat === 'en_cours' || etat === 'a_reprendre'
}

export function useRelanceVoix(lectureSeule: boolean, rafraichirReunions: () => void) {
  const { liste, rafraichir } = useTraitementsCourants()
  const { t, lang } = useLang()
  const [envois, setEnvois] = useState<Record<string, Envoi>>({})
  const depots = useRef(new Set<string>())
  const succesVus = useRef(new Set<string>())

  const { suiviParDocument, reussites } = useMemo(() => {
    const jobs = new Map<string, Traitement>()
    const termines: Traitement[] = []
    for (const job of liste?.traitements ?? []) {
      if (job.nature !== 'relance-voix' || !job.document_id) continue
      if (etatAffiche(job) === 'termine') termines.push(job)
      const precedent = jobs.get(job.document_id)
      // Une reprise conserve sa date de dépôt. Elle prime sur l'historique plus récent.
      const enFile = retenuDansLaFile(job)
      if (!precedent || (enFile === retenuDansLaFile(precedent) ? job.debut > precedent.debut : enFile)) {
        jobs.set(job.document_id, job)
      }
    }
    return { suiviParDocument: jobs, reussites: termines }
  }, [liste])

  useEffect(() => {
    const nouveaux = reussites.filter((job) => !succesVus.current.has(job.id))
    if (!nouveaux.length) return
    nouveaux.forEach((job) => succesVus.current.add(job.id))
    rafraichirReunions()
  }, [reussites, rafraichirReunions])

  useEffect(() => {
    setEnvois((courants) => {
      const restants = Object.entries(courants).filter(([id, envoi]) =>
        !envoi.traitement || envoi.traitement !== suiviParDocument.get(id)?.id)
      return restants.length < Object.keys(courants).length ? Object.fromEntries(restants) : courants
    })
  }, [suiviParDocument, envois])

  async function lancer(reunion: Reunion, id: string, reprise?: Traitement) {
    if (depots.current.has(id)) return
    depots.current.add(id)
    setEnvois((courants) => ({ ...courants, [id]: {} }))
    try {
      if (reprise) {
        await relancerTraitement(reprise.id)
        // Le même identifiant reste dans la file et le prochain relevé donne son nouvel état.
        setEnvois((courants) => {
          const restants = { ...courants }
          delete restants[id]
          return restants
        })
      } else {
        const { job_id } = await lancerRelanceVoix(reunion.retenu.name, porteeDocument(reunion.retenu.project_id))
        setEnvois((courants) => ({ ...courants, [id]: { traitement: job_id } }))
      }
    } catch (erreur) {
      setEnvois((courants) => ({ ...courants, [id]: { erreur } }))
    } finally {
      depots.current.delete(id)
      rafraichir()
    }
  }

  return (reunion: Reunion): RelanceVoix => {
    const id = reunion.retenu.id
    if (lectureSeule || reunion.relanceVoixIndisponible === 'voices.redo.readOnly') return {}
    const job = id ? suiviParDocument.get(id) : undefined
    const etat = job && etatAffiche(job)
    const succes = reussites.find((reussite) => reussite.document_id === id)
    if (!voixARefaire(reunion)) {
      return { terminee: reunion.retenu.diarization && Boolean(succes) }
    }
    const refus = reunion.relanceVoixIndisponible
    const raisonImpossible = refus ? t(RAISONS_INDISPONIBLES[refus] ?? 'meeting.voices.unavailable') : undefined
    if (!id) return { raison: raisonImpossible }
    const envoi = envois[id]
    if (envoi && !('erreur' in envoi) && (!envoi.traitement || envoi.traitement !== job?.id)) {
      return { attente: 'en_attente' }
    }
    if (etat === 'en_attente' || etat === 'en_cours') return { attente: etat }
    // Garder le bandeau actif le temps de relire la version que le traitement vient d'écrire.
    if (succes && succes.debut >= reunion.retenu.modified) return { attente: 'en_cours' }

    const erreurDepot = envoi && 'erreur' in envoi
      ? phraseDErreur(t, lang, envoi.erreur, t('meeting.voices.startFailed')) : undefined
    let raison = raisonImpossible ?? erreurDepot
    if (!raison && (etat === 'echec' || etat === 'bloque' || etat === 'a_reprendre')) {
      raison = traduireEtape(lang, {
        code: job?.erreur_code ?? (etat === 'a_reprendre' ? 'job.restart.required' : null),
        params: job?.erreur_params ?? {},
        message: t('traitements.failed'),
      })
    }
    return {
      raison, erreurDepot,
      lancer: reunion.relanceVoixPossible ? () => { void lancer(reunion, id, etat === 'a_reprendre' ? job : undefined) } : undefined,
    }
  }
}
