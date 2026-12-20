import { describe, expect, it } from 'vitest'
import css from '../App.css?raw'

// jsdom ne calcule pas la mise en page : on garde les RÈGLES (bande mobile, cibles de 44 px,
// mouvement réduit) ; la preuve visuelle vient des captures.
describe('CSS des traitements', () => {
  it('l\'indicateur et ses cibles font au moins 44 px', () => {
    expect(css).toMatch(/\.indicateur-traitements\s*\{[^}]*min-height:\s*44px/)
    expect(css).toMatch(/\.traitement-ouvrir\s*\{[^}]*min-height:\s*44px/)
    expect(css).toMatch(/\.panneau-traitements-tete \.icon-btn\s*\{[^}]*min-width:\s*44px/)
  })

  it('place l’indicateur avec son texte sur une seconde ligne de l’en-tête mobile', () => {
    expect(css).toMatch(/\.barre-traitements\s*\{[^}]*grid-area:\s*2 \/ 1 \/ auto \/ -1/)
    expect(css).toMatch(/\.app:has\(\.barre-traitements \.indicateur-traitements\) \{ --hauteur-tete: 100px/)
    expect(css).not.toMatch(/\.indicateur-texte\s*\{[^}]*display:\s*none/)
  })

  it('sur mobile le panneau occupe la fenêtre sous l’en-tête et défile à l’intérieur', () => {
    expect(css).toMatch(/\.panneau-traitements\s*\{[^}]*top:\s*var\(--hauteur-tete\)[^}]*bottom:\s*0[^}]*max-height:\s*none/)
    expect(css).toMatch(/\.panneau-traitements\s*\{[^}]*overflow-y:\s*auto/)
  })

  it('coupe l\'animation du signal quand le mouvement réduit est demandé', () => {
    const i = css.lastIndexOf('@media (prefers-reduced-motion: reduce)')
    expect(css.slice(i)).toMatch(/\.indicateur-signal \.icon[^{]*\{[^}]*animation:\s*none/)
  })

  it('le bouton « Annuler » a une cible d\'au moins 44 px et la pastille « Annulé » est NEUTRE', () => {
    expect(css).toMatch(/\.traitement-annuler\s*\{[^}]*min-height:\s*44px/)
    // Compact : la carte est une colonne qui étire ses enfants ; le bouton s'aligne à gauche et prend la
    // largeur de son texte, sans perdre sa hauteur tactile.
    expect(css).toMatch(/\.traitement-annuler\s*\{[^}]*align-self:\s*flex-start/)
    const regle = css.match(/\.etat-annule\s*\{([^}]*)\}/)?.[1] ?? ''
    expect(regle).not.toBe('')
    // Neutre : jamais les couleurs d'erreur ni de succès ; uniquement des variables du thème (clair ET sombre).
    expect(regle).not.toMatch(/--err|--off|--ok|#[0-9a-f]{3,6}/i)
    expect(regle).toMatch(/var\(--(muted|panel-2|border|text)/)
  })
})
