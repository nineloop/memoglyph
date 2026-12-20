import { useCallback, useState } from 'react'
import { phraseDErreur } from '../lib/erreurs'
import { pluralKey } from '../lib/i18n'
import { useLang } from '../lib/langContext'
import type { TypeReunion } from '../lib/typesReunion'
import { ChoixTypeReunion } from './ChoixTypeReunion'
import { Icon } from './Icon'
import { MenuBibliotheque } from './MenuBibliotheque'

type Props = {
  projet: string
  type: TypeReunion
  nombreRapports?: number
  ouvert: boolean
  surBasculer: (ouvert: boolean) => void
  surAppliquer?: (type: TypeReunion) => Promise<void>
  surApplique: (type: TypeReunion) => void
}

export function TypeProjet({ projet, type, nombreRapports, ouvert, surBasculer, surAppliquer, surApplique }: Props) {
  const { t, lang } = useLang()
  const [choix, setChoix] = useState(type)
  const [enCours, setEnCours] = useState(false)
  const [erreur, setErreur] = useState('')
  const basculer = useCallback((ouvrir: boolean) => {
    if (ouvrir) { setChoix(type); setErreur('') }
    surBasculer(ouvrir)
  }, [surBasculer, type])
  const libelle = t(`project.type.name.${type}`)
  const badge = <><Icon name="report" /><span>{libelle}</span></>

  if (!surAppliquer) {
    return <span className="type-projet-lecture" title={t('project.type.readOnly')}>{badge}</span>
  }
  const appliquer = surAppliquer
  async function enregistrer(fermer: () => void) {
    if (enCours || choix === type) return
    setEnCours(true)
    setErreur('')
    try {
      await appliquer(choix)
      surApplique(choix)
      fermer()
    } catch (e) {
      setErreur(phraseDErreur(t, lang, e, t('project.type.error')))
    } finally {
      setEnCours(false)
    }
  }

  return (
    <MenuBibliotheque classe="menu-type-projet" titre={t('project.type.title')}
      libelle={t('project.type.choose', { type: libelle })} ouvert={ouvert} surBasculer={basculer}
      enfantsBouton={<>{badge}<Icon name="chevron-down" /></>}
      enfants={(fermer) => (
        <form className="type-projet-form" onSubmit={(event) => { event.preventDefault(); void enregistrer(fermer) }}>
          <p className="type-projet-intro">{t('project.type.appliesTo', { projet })}</p>
          <ChoixTypeReunion valeur={choix} actuel={type} desactive={enCours} surChoisir={setChoix} />
          <div className="type-projet-pied">
            {erreur && <p className="error" role="alert">{erreur}</p>}
            <p className="small muted">{choix === type ? t('project.type.selectAnother')
              : nombreRapports ? t(pluralKey('project.type.existing', nombreRapports, lang), { n: nombreRapports })
              : t('project.type.existing.zero')}</p>
            <button type="submit" className="btn accent" disabled={choix === type || enCours}>
              {t(enCours ? 'project.type.applying' : 'project.type.apply')}
            </button>
          </div>
        </form>
      )} />
  )
}
