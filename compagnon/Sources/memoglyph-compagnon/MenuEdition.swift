import AppKit
import CaptureCore

@MainActor
func menuPrincipal(_ langue: Langue) -> NSMenu {
    let principal = NSMenu()
    // AppKit réserve le premier sous-menu au nom de l’application.
    let application = NSMenuItem()
    application.submenu = NSMenu()
    principal.addItem(application)

    let titre = Texte.phrase(.menuEdition, langue)
    let edition = NSMenu(title: titre)
    let commandes: [(Cle, Selector, String)] = [
        (.menuCouper, #selector(NSText.cut(_:)), "x"),
        (.menuCopier, #selector(NSText.copy(_:)), "c"),
        (.menuColler, #selector(NSText.paste(_:)), "v"),
        (.menuToutSelectionner, #selector(NSText.selectAll(_:)), "a"),
    ]
    for (cle, action, touche) in commandes {
        let item = NSMenuItem(title: Texte.phrase(cle, langue), action: action, keyEquivalent: touche)
        item.keyEquivalentModifierMask = .command
        // AppKit cherche le premier répondant de la fenêtre active.
        item.target = nil
        edition.addItem(item)
    }
    let rubrique = NSMenuItem(title: titre, action: nil, keyEquivalent: "")
    rubrique.submenu = edition
    principal.addItem(rubrique)
    return principal
}
