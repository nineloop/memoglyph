import { useId } from 'react'
import { useLang } from '../lib/langContext'
import { GROUPES_TYPES, type TypeReunion } from '../lib/typesReunion'

type Props = {
  valeur: TypeReunion
  actuel?: TypeReunion
  desactive?: boolean
  surChoisir: (type: TypeReunion) => void
}

export function ChoixTypeReunion({ valeur, actuel, desactive, surChoisir }: Props) {
  const { t } = useLang()
  const nom = useId()
  return (
    <div className="choix-type-reunion" role="radiogroup" aria-label={t('project.type.title')}>
      {GROUPES_TYPES.map(({ id, types }) => (
        <section key={id} role="group" aria-labelledby={`${nom}-${id}`}>
          <h3 id={`${nom}-${id}`}>{t(`project.type.${id}`)}</h3>
          {types.map((type) => (
            <label key={type} className="choix-type-reunion-option">
              <input type="radio" name={nom} value={type} checked={valeur === type}
                     aria-label={t(`project.type.name.${type}`)} aria-describedby={`${nom}-${type}-description`}
                     disabled={desactive} onChange={() => surChoisir(type)} />
              <span>
                <strong>{t(`project.type.name.${type}`)}</strong>
                <small id={`${nom}-${type}-description`}>{t(`project.type.description.${type}`)}</small>
              </span>
              {actuel === type && valeur !== type && <em>{t('project.type.current')}</em>}
            </label>
          ))}
        </section>
      ))}
    </div>
  )
}
