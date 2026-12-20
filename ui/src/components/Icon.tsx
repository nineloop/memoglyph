import type { ReactNode } from 'react'

export type IconName =
  | 'alert' | 'archive' | 'arrow-left' | 'check' | 'chevron-down' | 'chevron-up' | 'clock' | 'close' | 'cpu' | 'error'
  | 'feather' | 'folder' | 'menu' | 'monitor' | 'moon' | 'more' | 'plus' | 'refresh'
  | 'pause' | 'play' | 'report' | 'write' | 'search' | 'settings' | 'sparkles' | 'sun'
  | 'trash' | 'upload' | 'users' | 'volume'
  | 'meetings' | 'assistant' | 'voices' | 'maintenance' | 'processing' | 'usage'
  | 'devices' | 'privacy' | 'online' | 'sort' | 'filter' | 'share' | 'read-only' | 'unclassified' | 'to-check'

const glyphs: Record<IconName, ReactNode | string> = {
  alert: <><path d="M10.3 3.3 2.6 16.5a1 1 0 0 0 .9 1.5h15a1 1 0 0 0 .9-1.5L11.7 3.3a.8.8 0 0 0-1.4 0Z"/><path d="M11 8v4"/><path d="M11 15h.01"/></>,
  archive: <><path d="M4 7h14v11H4z"/><path d="M3 3h16v4H3z"/><path d="M9 11h4"/></>,
  'arrow-left': 'retour',
  check: 'coche',
  'chevron-down': 'bas',
  'chevron-up': 'haut',
  clock: 'en-attente',
  close: 'fermer',
  cpu: <><rect x="5" y="5" width="12" height="12" rx="2"/><path d="M8 2v3M14 2v3M8 17v3M14 17v3M2 8h3M2 14h3M17 8h3M17 14h3"/></>,
  error: 'echec',
  feather: <><path d="M19 3c-6.5.2-11.4 3.2-13.8 8.2L3 16l4.8-2.2C12.8 11.4 15.8 6.5 16 0"/><path d="M6 16 3 19"/></>,
  folder: 'projet',
  menu: <><path d="M4 6h14"/><path d="M4 11h14"/><path d="M4 16h14"/></>,
  monitor: <><rect x="3" y="4" width="16" height="11" rx="1.5"/><path d="M8 19h6M11 15v4"/></>,
  moon: <path d="M17.5 12.5A6.5 6.5 0 1 1 9.5 4.5a5 5 0 0 0 8 8Z"/>,
  pause: 'pause',
  play: 'lire',
  more: 'plus-de',
  plus: 'plus',
  refresh: 'refaire',
  report: 'compte-rendu',
  write: 'rediger',
  search: 'chercher',
  settings: 'reglages',
  sparkles: 'voix',
  sun: <><circle cx="11" cy="11" r="4"/><path d="M11 2v2M11 18v2M2 11h2M18 11h2M4.6 4.6l1.4 1.4M16 16l1.4 1.4M17.4 4.6 16 6M6 16l-1.4 1.4"/></>,
  trash: 'corbeille',
  upload: 'ajouter',
  users: <><circle cx="8" cy="8" r="3"/><path d="M2.5 18c.4-3.2 2.2-5 5.5-5s5.1 1.8 5.5 5"/><path d="M14 6.5a3 3 0 0 1 0 5.5m1 1c2.5.4 3.8 2 4 5"/></>,
  volume: <><path d="M4 9h3l4-4v12l-4-4H4z"/><path d="M14 8a4 4 0 0 1 0 6m2-8a7 7 0 0 1 0 10"/></>,
  meetings: 'reunions',
  assistant: 'assistant',
  voices: 'voix',
  maintenance: 'entretien',
  processing: 'en-cours',
  usage: 'usage',
  devices: 'appareils',
  privacy: 'confidentiel',
  online: 'en-ligne',
  sort: 'trier',
  filter: 'filtrer',
  share: 'partager',
  'read-only': 'lecture-seule',
  'to-check': 'a-verifier',
  unclassified: 'non-classe',
}

export function Icon({ name, className = '' }: { name: IconName; className?: string }) {
  const dessin = glyphs[name]
  const symbole = typeof dessin === 'string'
  return (
    <svg className={`icon ${className}`} viewBox={symbole ? '0 0 24 24' : '0 0 22 22'} fill="none"
         stroke="currentColor" strokeWidth={symbole ? 1.8 : 1.7} strokeLinecap="round"
         strokeLinejoin="round" aria-hidden="true">
      {symbole ? <use href={`/brand/icones.svg#i-${dessin}`} /> : dessin}
    </svg>
  )
}
