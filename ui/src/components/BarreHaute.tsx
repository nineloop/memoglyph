import type { FormEvent, MouseEvent, ReactNode } from 'react'
import { useLang } from '../lib/langContext'
import { ecrireUrl } from '../lib/urlState'
import { Icon } from './Icon'
import { MenuReglages } from './MenuReglages'

const NAVIGATION = [
  { vue: 'library', libelle: 'app.nav.library', icone: 'meetings' },
  { vue: 'transcribe', libelle: 'app.nav.transcribe', icone: 'upload' },
  { vue: 'ask', libelle: 'app.nav.ask', icone: 'assistant' },
] as const

type Destination = (typeof NAVIGATION)[number]['vue'] | 'search' | 'voices' | 'usage' | 'maintenance'

type Props = {
  llm: boolean
  diarisation: boolean
  llmEtat: string
  /** Configuration pas encore reçue : on n'affiche pas de pastilles rouges trompeuses. */
  servicesInconnus?: boolean
  recherche: string
  surRecherche: (saisie: string) => void
  surChangerRecherche: (saisie: string) => void
  vue: string
  surNaviguer: (vue: Destination) => void
  lectureSeule: boolean
  corbeille: number
  indicateur?: ReactNode
}

export function BarreHaute({ llm, diarisation, llmEtat, servicesInconnus = false, recherche, surRecherche, surChangerRecherche,
                             vue, surNaviguer, lectureSeule, corbeille, indicateur }: Props) {
  const { t } = useLang()

  function accueil(e: MouseEvent<HTMLAnchorElement>) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
    e.preventDefault()
    surNaviguer('library')
  }

  function soumettre(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    surRecherche(recherche)
  }

  return (
    <header className="contextbar barre-haute">
      <a className="brand" href={ecrireUrl({ vue: 'library' })} onClick={accueil} aria-label={t('barre.home')}>
        <span className="brand-mark" aria-hidden="true">
          <img src="/brand/memoglyph-symbole-sombre.svg" alt="" />
        </span>
        <span>Memoglyph</span>
      </a>

      <nav className="navigation-haute" aria-label={t('app.nav.main')}>
        {NAVIGATION.map(({ vue: cible, libelle, icone }) => (
          <button key={cible} type="button" className="navigation-haute-item"
                  aria-current={vue === cible ? 'page' : undefined} onClick={() => surNaviguer(cible)}>
            <Icon name={icone} />
            <span>{t(libelle)}</span>
          </button>
        ))}
      </nav>

      <div className="barre-traitements">{indicateur}</div>

      {vue !== 'search' && (
        <div className="barre-recherche">
          <form className="global-search" role="search" onSubmit={soumettre}>
            <button type="submit" aria-label={t('app.search.submit')} title={t('app.search.submit')}><Icon name="search" /></button>
            <input type="search" value={recherche} onChange={(e) => surChangerRecherche(e.target.value)}
                   aria-label={t('app.search.label')} placeholder={t('app.search.placeholder')} />
          </form>
          <button type="button" className="recherche-mobile" aria-label={t('app.search.open')}
                  title={t('app.search.open')} onClick={() => surNaviguer('search')}>
            <Icon name="search" />
          </button>
        </div>
      )}

      <MenuReglages vue={vue} surNaviguer={surNaviguer} lectureSeule={lectureSeule} corbeille={corbeille}
        etatServices={!servicesInconnus && (
          <div className="status-dots" aria-label={t('app.status.services')}>
            <span className={llm ? 'dot ok' : 'dot off'} title={llmEtat}>{t('app.pill.model')}</span>
            <span className={diarisation ? 'dot ok' : 'dot off'} title={t('app.status.diarization')}>{t('app.pill.speakers')}</span>
          </div>
        )} />
    </header>
  )
}
