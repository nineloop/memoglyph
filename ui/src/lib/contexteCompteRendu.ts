import type { AppConfig } from '../api'
import { estEnLigne, estInterdit, estPret, type FournisseurConnu } from './fournisseurs'
import type { MessageKey } from './messages'

export const REFUS_CONTEXTE_COMPTE_RENDU = 'step.error.contextExceeded'

export function configCompteRendu(config: AppConfig): AppConfig {
  const ovh = config.ovh_compte_rendu
  if (!ovh) return config
  return {
    ...config,
    llm_ready: { ...config.llm_ready, ovh: ovh.pret },
    llm_models: { ...config.llm_models, ovh: ovh.modele },
    llm_providers: [...(config.llm_providers ?? []), 'ovh'],
    llm_etats: config.llm_etats && {
      ...config.llm_etats, ovh: { lieu: 'en_ligne', etat: ovh.pret ? 'pret' : 'non_configure' },
    },
  }
}

export function aideContexteCompteRendu(
  fournisseurs: readonly FournisseurConnu[] | null,
  ultra: boolean,
  cloudUltra: boolean,
): MessageKey | undefined {
  if (ultra && !cloudUltra) return 'regenerer.context.ownerConsent'
  if (fournisseurs === null) return undefined
  const enLignePossible = fournisseurs.some((f) => estEnLigne(f) && estPret(f) && !estInterdit(f, ultra, cloudUltra))
  return enLignePossible ? 'regenerer.context.online' : 'regenerer.context.configure'
}
