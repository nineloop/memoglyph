import { useCallback, useEffect, useId, useRef } from 'react'
import type { ReactNode, RefObject } from 'react'
import { useLang } from '../lib/langContext'
import { Icon } from './Icon'

type Props = {
  titre: string
  libelle: string
  ouvert: boolean
  surBasculer: (ouvert: boolean) => void
  enfantsBouton: ReactNode
  enfants: (fermer: () => void) => ReactNode
  bouton?: RefObject<HTMLButtonElement | null>
  actif?: boolean
  classe?: string
}

export function MenuBibliotheque({
  titre, libelle, ouvert, surBasculer, enfantsBouton, enfants, bouton, actif, classe,
}: Props) {
  const { t } = useLang()
  const id = useId()
  const tete = useRef<HTMLDivElement>(null)
  const dialogue = useRef<HTMLDialogElement>(null)
  const boutonInterne = useRef<HTMLButtonElement>(null)
  const retour = bouton ?? boutonInterne

  const fermer = useCallback(() => {
    dialogue.current?.close?.()
    surBasculer(false)
    retour.current?.focus({ preventScroll: true })
  }, [retour, surBasculer])

  useEffect(() => {
    const panneau = dialogue.current
    const cadre = tete.current
    if (!ouvert || !panneau || !cadre) return
    const mobile = window.matchMedia?.('(max-width: 600px)')
    const placer = () => {
      if (panneau.open) panneau.close?.()
      panneau.removeAttribute('open')
      if (mobile?.matches && typeof panneau.showModal === 'function') {
        panneau.setAttribute('aria-modal', 'true')
        panneau.showModal()
      } else {
        panneau.removeAttribute('aria-modal')
        panneau.setAttribute('open', '')
      }
      panneau.querySelector<HTMLButtonElement>('.menu-bibliotheque-fermer')?.focus({ preventScroll: true })
    }
    const clicExterieur = (event: PointerEvent) => {
      if (!(event.target instanceof Node) || cadre.contains(event.target)) return
      surBasculer(false)
    }
    const echap = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      fermer()
    }
    placer()
    mobile?.addEventListener?.('change', placer)
    document.addEventListener('pointerdown', clicExterieur)
    document.addEventListener('keydown', echap, true)
    return () => {
      mobile?.removeEventListener?.('change', placer)
      document.removeEventListener('pointerdown', clicExterieur)
      document.removeEventListener('keydown', echap, true)
      if (panneau.open) panneau.close?.()
    }
  }, [fermer, ouvert, surBasculer])

  return (
    <div className={classe ? `menu-bibliotheque ${classe}` : 'menu-bibliotheque'} ref={tete}>
      <button className={`btn menu-bibliotheque-bouton ${actif ? 'on' : ''}`} type="button" ref={retour}
              aria-label={libelle} aria-haspopup="dialog" aria-expanded={ouvert} aria-controls={ouvert ? id : undefined}
              onClick={() => surBasculer(!ouvert)}>
        {enfantsBouton}
      </button>
      {ouvert && (
        <dialog ref={dialogue} id={id} className="menu-bibliotheque-dialogue" aria-labelledby={`${id}-titre`}
                onCancel={(event) => { event.preventDefault(); fermer() }}
                onClick={(event) => { if (event.target === event.currentTarget) fermer() }}>
          <div className="menu-bibliotheque-tete">
            <h2 id={`${id}-titre`}>{titre}</h2>
            <button type="button" className="icon-action menu-bibliotheque-fermer"
                    aria-label={t('regenerer.close')} onClick={fermer}><Icon name="close" /></button>
          </div>
          {enfants(fermer)}
        </dialog>
      )}
    </div>
  )
}
