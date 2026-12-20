import AppKit

// `.accessory` garde le compagnon dans la barre des menus, comme LSUIElement dans l'Info.plist.
// Le menu principal installé au démarrage sert aux raccourcis des fenêtres.
MainActor.assumeIsolated {
    let application = NSApplication.shared
    let compagnon = Compagnon()
    application.delegate = compagnon
    application.setActivationPolicy(.accessory)
    application.run()
}
