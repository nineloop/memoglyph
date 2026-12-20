import { expect, it } from 'vitest'
import css from '../App.css?raw'

// Les dimensions réelles et les libellés se vérifient en navigateur, jusqu'à 320 px.
it('réserve une colonne par outil sur iPhone et trois entrées dans le reste de l’en-tête', () => {
  const debut = css.indexOf('@media (max-width: 820px)')
  const mobile = css.slice(debut, css.indexOf('\n}\n', debut))
  expect(mobile).toMatch(/\.barre-haute\s*\{[^}]*grid-template-columns:\s*minmax\(0, 1fr\) auto auto/)
  expect(mobile).toMatch(/\.navigation-haute-item\s*\{[^}]*flex-direction:\s*column/)
  expect(mobile).toMatch(/\.barre-recherche\s*\{[^}]*grid-area:\s*1 \/ 2/)
  expect(mobile).toMatch(/\.reglages\s*\{[^}]*grid-area:\s*1 \/ 3/)
  expect(mobile).toMatch(/\.recherche-mobile\s*\{\s*display:\s*grid/)
})
