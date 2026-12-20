import { useId, useRef } from 'react'
import { nomLangue } from '../lib/i18n'
import { useLang } from '../lib/langContext'
import { Icon } from './Icon'

export const LIBELLES_TRI = {
  recent: 'library.sort.recent',
  ancien: 'library.sort.oldest',
  titre: 'library.sort.title',
  duree: 'library.sort.duration',
} as const

export type TriReunions = keyof typeof LIBELLES_TRI
const TRIS = Object.keys(LIBELLES_TRI) as TriReunions[]

type Props = {
  mot: string
  surMot: (mot: string) => void
  tri: TriReunions
  surTri: (tri: TriReunions) => void
  langues: string[]
  langue: string
  surLangue: (langue: string) => void
  actualiser?: () => void
}

export function ReglagesListe({ mot, surMot, tri, surTri, langues, langue, surLangue, actualiser }: Props) {
  const { t, lang } = useLang()
  const id = useId()
  const champ = useRef<HTMLInputElement>(null)
  return (
    <div className="menu-bibliotheque-corps">
      <div className="tri-champ">
        <Icon name="filter" />
        <input ref={champ} type="search" className="search" aria-label={t('library.filter.aria')}
               placeholder={t('library.filter.placeholder')} value={mot} onChange={(e) => surMot(e.target.value)} />
        {mot && (
          <button type="button" className="icon-action tri-effacer" aria-label={t('library.filter.clearTitle')}
                  onClick={() => { surMot(''); champ.current?.focus({ preventScroll: true }) }}>
            <Icon name="close" />
          </button>
        )}
      </div>
      <fieldset role="radiogroup" className="tri-choix">
        <legend>{t('library.sort.aria')}</legend>
        {TRIS.map((cle) => (
          <label key={cle}>
            <input type="radio" name={`${id}-tri`} checked={tri === cle} onChange={() => surTri(cle)} />
            <span>{t(LIBELLES_TRI[cle])}</span>
          </label>
        ))}
      </fieldset>
      {langues.length >= 2 && (
        <fieldset role="radiogroup" className="tri-choix">
          <legend>{t('library.filter.language.aria')}</legend>
          {['', ...langues].map((code) => {
            const libelle = code ? nomLangue(code, lang) : t('library.filter.allLanguages')
            return (
              <label key={code}>
                <input type="radio" name={`${id}-langue`} checked={langue === code} onChange={() => surLangue(code)} />
                <span>{libelle.charAt(0).toLocaleUpperCase(lang) + libelle.slice(1)}</span>
              </label>
            )
          })}
        </fieldset>
      )}
      {actualiser && <button className="btn tri-actualiser" type="button" onClick={actualiser}>
        <Icon name="refresh" /> {t('nav.refresh')}
      </button>}
    </div>
  )
}
