import { describe, expect, it } from 'vitest'
import css from '../App.css?raw'

describe('barre haute au bureau étroit', () => {
  it('laisse rétrécir le champ Chercher sur une ligne sans écraser ses outils', () => {
    expect(css).toMatch(/\.barre-haute\s*\{[^}]*display:\s*flex[^}]*gap:\s*clamp\(/)
    expect(css).toMatch(/\.barre-recherche\s*\{[^}]*flex:\s*0 1 220px[^}]*min-width:\s*110px/)
    expect(css).toMatch(/\.reglages-bouton\s*\{[^}]*min-width:\s*44px/)
  })

  it('les éléments collants utilisent la hauteur de l’en-tête de 60 px', () => {
    expect(css).toMatch(/\.app\s*\{[^}]*--hauteur-tete:\s*60px/)
    expect(css).toMatch(/position:\s*sticky;\s*top:\s*var\(--hauteur-tete\)/)
    expect(css.match(/\.barre-haute\s*\{[^}]*\}/)?.[0]).not.toMatch(/flex-wrap:\s*wrap/)
  })

  it('ne garde aucune règle des contrôles retirés de la barre', () => {
    // Le conteneur du menu natif de portée, son libellé de rôle et l'en-tête de contexte n'existent
    // plus (`.project-select` reste : la fusion de voix s'en sert).
    expect(css).not.toMatch(/\.scope-picker\s*\{/)
    expect(css).not.toMatch(/\.context-heading\s*\{/)
  })
})
