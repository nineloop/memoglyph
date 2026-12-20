import { expect, it } from 'vitest'
import css from '../App.css?raw'

// La barre d’envoi partage la réserve du mini-lecteur avec le contenu de la page.
function regle(selecteur: string): string {
  const i = css.indexOf(`\n${selecteur} {`)
  return i < 0 ? '' : css.slice(i, css.indexOf('}', i) + 1)
}

it('la barre d’envoi reste collante et dégage le mini-lecteur', () => {
  const barre = regle('.ligne-envoi')
  expect(barre).toMatch(/position:\s*sticky/)
  expect(barre).toMatch(/bottom:\s*env\(safe-area-inset-bottom\)/)
  expect(css).toMatch(/:root\[data-lecteur\] \.ligne-envoi \{ bottom: var\(--reserve-lecteur\)/)
  expect(css).toMatch(/:root\[data-lecteur\] \.app-main \{ padding-bottom: var\(--reserve-lecteur\)/)
  expect(barre).toMatch(/background:\s*var\(--panel\)/)                  // opaque : le texte passe dessous sans se mêler
})
