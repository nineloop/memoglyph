import { useEffect, useState } from 'react'
import { getServices, type ServicesCompte } from '../api'
import { EVENEMENT_CLOUD_ULTRA } from './cloudUltra'
import { useLatestRequest } from './latestRequest'

const EVENEMENT_SERVICES = 'memoglyph:services'

export function annoncerServices(): void {
  window.dispatchEvent(new Event(EVENEMENT_SERVICES))
}

/** Libellé de lecture seule pour le modèle OVHcloud déclaré dans la configuration. */
export function nomModeleCompteRenduOvh(modele?: string): string | undefined {
  if (modele && /^([\w.-]+\/)?mistral[- ]small(?:[\w.-]*)$/i.test(modele)) return 'Mistral Small'
  return modele
}

export function useServicesCompte(destination?: string, sensibilite?: string): ServicesCompte | null {
  const [lecture, setLecture] = useState<{ cle: string; services: ServicesCompte } | null>(null)
  const cle = JSON.stringify([destination, sensibilite])
  const [debut, estCourante, invalider] = useLatestRequest()
  useEffect(() => {
    function lire() {
      const requete = debut()
      Promise.resolve().then(() => getServices(destination, sensibilite)).then((services) => {
        if (estCourante(requete)) setLecture({ cle, services })
      }).catch(() => {
        if (estCourante(requete)) setLecture(null)
      })
    }
    lire()
    window.addEventListener(EVENEMENT_SERVICES, lire)
    window.addEventListener(EVENEMENT_CLOUD_ULTRA, lire)
    window.addEventListener('focus', lire)
    return () => {
      invalider()
      window.removeEventListener(EVENEMENT_SERVICES, lire)
      window.removeEventListener(EVENEMENT_CLOUD_ULTRA, lire)
      window.removeEventListener('focus', lire)
    }
  }, [cle, debut, destination, estCourante, invalider, sensibilite])
  return lecture?.cle === cle ? lecture.services : null
}

/** Une valeur absente est résolue côté API sur la boucle locale. */
export function fournisseurAssistant(services?: ServicesCompte | null): string | undefined {
  const choix = services?.assistant_effectif
  return typeof choix === 'string' && choix !== 'local' ? choix : undefined
}
