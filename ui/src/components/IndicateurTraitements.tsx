import { useEffect, useState } from 'react'
import type { ListeTraitements } from '../api'
import { useLang } from '../lib/langContext'
import { comptes } from '../lib/traitements'
import { Icon } from './Icon'

const DUREE_ACCES_REPLI_MS = 24 * 60 * 60 * 1000

/** L'indicateur de la barre haute donne aussi accès aux traitements terminés après un repli. */
export function IndicateurTraitements({ liste, ouvert, surBasculer }: {
  liste: ListeTraitements | null
  ouvert: boolean
  surBasculer: () => void
}) {
  const { t } = useLang()
  const { enCours, enAttente, total } = comptes(liste)
  const decisions = liste?.traitements.filter((t) => t.etat_file &&
    ['a_reprendre', 'bloque', 'annule', 'attend_decision', 'echec'].includes(t.etat_file)).length ?? 0
  const accessibles = total + decisions
  // Tant que la liste est inconnue (pas encore reçue, ou relève en échec), aucun nombre n'est affirmé, zéro compris.
  const inconnue = liste === null
  const [expirationAtteinte, setExpirationAtteinte] = useState(0)
  const expirationRepli = liste?.traitements.reduce((derniere, t) =>
    t.statut === 'done' && t.repli_mistral ? Math.max(derniere, t.debut * 1000 + DUREE_ACCES_REPLI_MS) : derniere, 0) ?? 0
  const repliRecent = expirationRepli > Math.max(Date.now(), expirationAtteinte)

  useEffect(() => {
    if (!repliRecent) return
    const minuteur = window.setTimeout(() => setExpirationAtteinte(expirationRepli), expirationRepli - Date.now())
    return () => window.clearTimeout(minuteur)
  }, [expirationRepli, repliRecent])

  if (accessibles === 0 && !ouvert && !repliRecent) return null
  const etats = t('traitements.indicator.aria', { enCours, enAttente })
  const actions = decisions ? t('traitements.indicator.actions', { n: decisions }) : ''
  return (
    <button type="button" className={`indicateur-traitements ${ouvert ? 'on' : ''}`}
            aria-expanded={ouvert} aria-haspopup="dialog"
            aria-label={inconnue || (repliRecent && accessibles === 0) ? t('traitements.panel.title') : [etats, actions].filter(Boolean).join(' · ')}
            onClick={surBasculer}>
      <span className="indicateur-signal" aria-hidden="true">
        <Icon name="processing" className={enCours > 0 ? 'indicateur-rotation' : ''} />
      </span>
      <span className="indicateur-texte">
        {[enCours > 0 && t('traitements.indicator.running', { n: enCours }),
          enAttente > 0 && t('traitements.indicator.waiting', { n: enAttente }), actions].filter(Boolean).join(' · ')
          || t('traitements.panel.title')}
      </span>
    </button>
  )
}
