import AppKit
import CaptureAudio
import CaptureCore

/// L'icône de la barre de menus : démarrer en Visio (micro et son de l'application) ou en
/// Replay (son d'un processus seul), arrêter, envoyer à Memoglyph, retrouver les captures.
/// Rien ne démarre sans un choix explicite, et chaque démarrage passe par les rappels de
/// `Rappels` et affiche la destination.
@MainActor
final class Compagnon: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private var icone: NSStatusItem!
    private lazy var pastille = Pastille { [weak self] in self?.arreter() }
    private var etat = EtatPastille.cachee
    private var enregistreur: Enregistreur?
    private var moniteur: Moniteur?
    private var minuterie: Timer?
    private var enCours: (cible: String, visio: Bool, fichier: URL, suivi: ProcessusDecrit?)?
    private var relevesDepuisPeripherique = 0
    private var remplacants: [ProcessusDecrit] = []
    private var disparuSignale = false

    private var liaison = Trousseau.lire()
    private var joignable: Bool?
    /// Le jeton est-il refusé ? Posé par tout appel qui rend 401 ou 403, levé par un appel réussi ou une nouvelle liaison.
    private var liaisonRefusee = false
    private var projets: [Projet] = []
    private var file = FileRenvoi()
    private let langue = Langue.systeme
    /// Où en est chaque capture, par fichier (l'état, pas la phrase : la phrase se traduit à l'affichage).
    private var etats: [String: EtatCapture] = [:]
    /// Renvois automatiques déjà faits, par fichier ; remis à zéro par un renvoi manuel.
    private var renvois: [String: Int] = [:]
    private var minuteries: [String: DispatchWorkItem] = [:]
    /// Liens de repli quand le serveur ne donne pas encore la projection de la capture.
    private var pretes: [String: (projet: String?, meetingId: String?)] = [:]
    /// La correspondance avec le serveur pour un envoi accepté pendant cette session.
    private var suivis: [String: String] = [:]
    private var comptes: Comptes?
    private var lectureCapturesEnCours = false
    private var releveCaptures: DispatchWorkItem?
    private var generationLiaison = 0
    private var travauxANotifier: Set<String> = []
    private lazy var notifications = NotificationsCapture(langue: langue) { [weak self] reunion, projet, identifiant in
        guard let self, let liaison = self.liaison, !self.liaisonRefusee,
              self.identifiantLiaisonNotification == identifiant else { return }
        NSWorkspace.shared.open(ClientMemoglyph.lien(adresse: liaison.adresse, projet: projet, reunion: reunion))
    }
    private var autorisationNotification: AutorisationNotification { notifications?.autorisation ?? .desactivee }

    /// Les captures restent sur ce Mac, envoyées ou non : Memoglyph en reçoit une copie. Pour un essai
    /// (`MEMOGLYPH_COMPAGNON_SERVICE`), le dossier — donc la file de renvoi — et le réglage du projet
    /// sont à part : l'essai ne touche pas aux captures du compagnon habituel.
    static let dossier = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("Memoglyph/\(Espace.nomDuDossier(service: Trousseau.service))", isDirectory: true)
    private static let fichierFile = dossier.appendingPathComponent(".envoi-en-attente.json")
    private static let cleProjet = Espace.cleDuProjet(service: Trousseau.service)
    private static let cleInvitation = "\(Trousseau.service).invitation-notifications"
    private static let cleLiaisonNotification = "\(Trousseau.service).liaison-notifications"

    private var identifiantLiaisonNotification: String {
        if let identifiant = UserDefaults.standard.string(forKey: Self.cleLiaisonNotification) { return identifiant }
        let identifiant = UUID().uuidString
        UserDefaults.standard.set(identifiant, forKey: Self.cleLiaisonNotification)
        return identifiant
    }

    private var projetChoisi: String? {
        get { UserDefaults.standard.string(forKey: Compagnon.cleProjet) }
        set { UserDefaults.standard.set(newValue, forKey: Compagnon.cleProjet) }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.mainMenu = menuPrincipal(langue)
        notifications?.actualiser()
        icone = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        let menu = NSMenu()
        menu.delegate = self
        icone.menu = menu
        let donnees = try? Data(contentsOf: Compagnon.fichierFile)
        if let lue = FileRenvoi.lireOuNil(donnees) {
            file = lue
            enregistrerFile()   // une file d'une version antérieure reçoit ses identifiants de capture, une fois pour toutes
        } else if donnees != nil {
            // Illisible : mise de côté, jamais écrasée par une file vide.
            let ecart = Compagnon.fichierFile.deletingLastPathComponent().appendingPathComponent(".envoi-en-attente.illisible.json")
            try? FileManager.default.moveItem(at: Compagnon.fichierFile, to: ecart)
        }
        dessinerIcone()
        rafraichir()
        // Une capture restée dans la file (Memoglyph arrêté, Mac éteint) repart seule, sans geste.
        renvoyer()
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if enregistreur != nil { arreter(inviterAuxNotifications: false) }
        return .terminateNow
    }

    // MARK: - Menu

    func menuNeedsUpdate(_ menu: NSMenu) {
        rafraichir()
        notifications?.actualiser()
        menu.removeAllItems()
        if let enCours, etat.visible {
            let enregistrement = element(t(.menuEnregistrement), #selector(ligneSansAction))
            enregistrement.subtitle = enCours.cible
            let symboleRouge = NSImage(systemSymbolName: "record.circle.fill", accessibilityDescription: nil)?
                .withSymbolConfiguration(.init(hierarchicalColor: .systemRed))
            symboleRouge?.isTemplate = false
            enregistrement.image = symboleRouge
            enregistrement.badge = NSMenuItemBadge(string: etat.temps(maintenant: maintenant()))
            menu.addItem(enregistrement)
            for (p, nom) in zip(remplacants, titresDesProcessus(remplacants.map(\.nom))) {
                let item = element(t(.menuReprendreSur, ["nom": nom]), #selector(reprendre))
                item.representedObject = p.pid
                menu.addItem(item)
            }
            menu.addItem(element(t(.menuArreter), #selector(arreterDepuisMenu), touche: "."))
        } else {
            menu.addItem(enteteLiaison())
            menu.addItem(.separator())
            commandesEnregistrement().forEach { menu.addItem($0) }
        }
        let captures = lignesCaptures()
        if !captures.isEmpty {
            menu.addItem(.separator())
            menu.addItem(.sectionHeader(title: t(.menuCaptures)))
            captures.forEach { menu.addItem($0.element($0.titre)) }
        }
        menu.addItem(.separator())
        menu.addItem(element(t(.menuReunions), #selector(ouvrirReunions), touche: "o"))
        if enCours == nil {
            menu.addItem(sousMenuProjet())
            menu.addItem(sousMenuReglages())
        }
        menu.addItem(element(t(.menuQuitter), #selector(quitter), touche: "q"))
    }

    private func etatLiaison() -> Texte.Pastille {
        Texte.etatDeLaLiaison(lie: liaison != nil, joignable: joignable,
                             derniereIssue: liaisonRefusee ? .jetonRefuse : nil)
    }

    private func enteteLiaison() -> NSMenuItem {
        let etat = etatLiaison()
        let item = element(etat == .horsLigne ? t(.menuMemoglyphArrete) : "Memoglyph", #selector(ligneSansAction))
        item.image = NSImage(systemSymbolName: "waveform.circle", accessibilityDescription: nil)
        switch etat {
        case .liee: item.subtitle = t(.menuLiaisonActive)
        case .horsLigne: item.subtitle = t(.menuCapturesEnAttente)
        case .nonRelie: item.subtitle = t(.menuLiaisonNonRelie)
        case .verification: item.subtitle = t(.menuLiaisonVerification)
        case .refusee: item.subtitle = Texte.pastille(etat, langue)
        }
        return item
    }

    private func t(_ cle: Cle, _ valeurs: [String: String] = [:]) -> String { Texte.phrase(cle, langue, valeurs) }

    private enum ActionCapture {
        case ouvrir(projet: String?, reunion: String?)
        case suivre
        case renvoyer(String)
        case montrer(String)
    }

    private struct LigneCaptureMenu {
        let travail: String?
        let fichier: String
        let date: Date?
        let element: (String) -> NSMenuItem
    }

    private func lignesCaptures() -> [(travail: String?, titre: String, element: (String) -> NSMenuItem)] {
        let distantes = comptes?.captures.filter { $0.capture != nil } ?? []
        let travaux = Set(distantes.map(\.id))
        let reunions = Set(distantes.compactMap { ligne -> String? in
            guard case .prete(_, _, let reunion, _)? = ligne.capture else { return nil }
            return reunion
        })
        // Une capture en file a sa ligne même avant que le premier envoi ait renseigné son état.
        let enFile = Set(file.captures.map(\.fichier))
        let locales = enFile.union(etats.keys).sorted(by: >).compactMap { fichier -> LigneCaptureMenu? in
            if !enFile.contains(fichier) {
                guard suivis[fichier].map(travaux.contains) != true,
                      pretes[fichier]?.meetingId.map(reunions.contains) != true else { return nil }
            }
            let etat = etats[fichier]
            return LigneCaptureMenu(travail: nil, fichier: fichier,
                                    date: NomCapture.date(fichier)) { titre in
                self.ligneLocale(fichier, etat, titre: titre)
            }
        }
        let refus = (file.refus ?? [:]).sorted { $0.key > $1.key }.map { fichier, refus in
            LigneCaptureMenu(travail: nil, fichier: fichier,
                             date: NomCapture.date(fichier)) { titre in
                self.ligneRefusee(fichier, refus, titre: titre)
            }
        }
        let serveur = distantes.compactMap { ligne -> LigneCaptureMenu? in
            guard let capture = ligne.capture else { return nil }
            let fichier = NomCapture.fichierAvecExtension(ligne.titre)
            return LigneCaptureMenu(travail: ligne.id, fichier: fichier,
                                    date: NomCapture.date(fichier) ?? ligne.depose) { titre in
                self.ligneServeur(titre, capture)
            }
        }
        let lignes = (serveur + locales + refus).sorted { ($0.date ?? .distantPast) > ($1.date ?? .distantPast) }
        return zip(lignes, Self.titresCaptures(lignes.map(\.fichier), langue)).map { ligne, titre in
            (ligne.travail, titre, ligne.element)
        }
    }

    static func titresCaptures(_ fichiers: [String], _ langue: Langue) -> [String] {
        let titres = fichiers.map { Texte.titreCaptureLocale($0, langue) }
        let parTitre = Dictionary(grouping: titres, by: { $0 })
        return zip(fichiers, titres).map { fichier, titre in
            let homonymes = (parTitre[titre]?.count ?? 0) > 1
            return homonymes ? Texte.titreCaptureLocale(fichier, langue, avecHeure: true) : titre
        }
    }

    private func ligneServeur(_ titre: String, _ etat: EtatCaptureServeur) -> NSMenuItem {
        let statut = Texte.statutServeur(etat, langue)
        switch etat {
        case .enAttente:
            return elementCapture(titre, statut.sousTitre, "clock", .systemOrange, .suivre, .menuOuvrirSuivi)
        case .transcription:
            return elementCapture(titre, statut.sousTitre, "waveform", .systemBlue, .suivre, .menuOuvrirSuivi)
        case .aRelancer:
            return elementCapture(titre, statut.sousTitre, "exclamationmark.circle", .systemRed, .suivre, .menuOuvrirSuivi)
        case .indisponible:
            return elementCapture(titre, statut.sousTitre, "exclamationmark.circle", .systemGray)
        case .prete(_, let compteRendu, let reunion, let projet):
            let ouvrir = ActionCapture.ouvrir(projet: projet, reunion: reunion)
            switch compteRendu {
            case .aFaire where statut.principal == .captureVoixARefaire:
                return elementCapture(titre, statut.sousTitre, "person.wave.2", .systemOrange, ouvrir, .menuOuvrirRelancer)
            case .aFaire:
                return elementCapture(titre, statut.sousTitre, "doc.text", .systemTeal, ouvrir, .menuOuvrirRediger)
            case .redaction:
                return elementCapture(titre, statut.sousTitre, "pencil", .systemBlue, ouvrir, .menuOuvrir)
            case .pret:
                return elementCapture(titre, statut.sousTitre, "checkmark.circle", .systemGreen, ouvrir, .menuOuvrir)
            case .aRefaire:
                return elementCapture(titre, statut.sousTitre, "exclamationmark.circle", .systemRed, ouvrir, .menuOuvrirRegenerer)
            }
        }
    }

    private func ligneLocale(_ fichier: String, _ etat: EtatCapture?, titre: String) -> NSMenuItem {
        switch etat {
        case nil, .sansLiaison?, .attente?, .nonEnvoyee?:
            let aide = etat.map { Texte.ligne($0, actifs: comptes?.actifs ?? 0, langue) }
            return elementCapture(titre, t(.capturePasEnvoyee), "clock", .systemOrange, .renvoyer(fichier), .menuRenvoyer,
                                  aide: aide, actionVisible: true)
        case .envoi?:
            return elementCapture(titre, t(.captureEnvoiMenu), "arrow.up.circle", .systemBlue)
        case .recue?, .traitement(_, _, true)?:
            return ligneServeur(titre, .enAttente)
        case .traitement?:
            return ligneServeur(titre, .transcription(etape: nil, total: nil))
        case .prete?:
            let lien = pretes[fichier]
            return elementCapture(titre, t(.captureTranscriptPret), "doc.text", .systemTeal,
                                  .ouvrir(projet: lien?.projet, reunion: lien?.meetingId), .menuOuvrirRediger)
        case .echecTraitement?:
            return ligneServeur(titre, .aRelancer)
        case .suiviInterrompu(let cause)?:
            return elementCapture(titre, Texte.ligne(.suiviInterrompu(cause), langue), "exclamationmark.circle", .systemOrange,
                                  .suivre, .menuOuvrirSuivi)
        }
    }

    private func ligneRefusee(_ fichier: String, _ refus: RefusCapture, titre: String) -> NSMenuItem {
        switch refus {
        case .muette:
            return elementCapture(titre, t(.captureAucunSon), "exclamationmark.circle", .systemRed, .montrer(fichier),
                                  .menuVoirFichier, aide: t(.captureAucunSonAide), actionVisible: true)
        case .tropCourte(let minimum, let duree):
            let raison = Texte.raison(.audioTropCourt(minimum: minimum, duree: duree), langue)
            return elementCapture(titre, Texte.sousTitreAudioTropCourt(duree, langue), "exclamationmark.circle",
                                  .systemRed, .montrer(fichier), .menuVoirFichier, aide: raison, actionVisible: true)
        }
    }

    private func elementCapture(_ titre: String, _ sousTitre: String, _ symbole: String, _ couleur: NSColor,
                                _ action: ActionCapture? = nil, _ libelle: Cle? = nil,
                                aide: String? = nil, actionVisible: Bool = false) -> NSMenuItem {
        let item = NSMenuItem(title: titre, action: action == nil ? nil : #selector(agirSurCapture), keyEquivalent: "")
        item.target = self
        item.representedObject = action
        item.subtitle = sousTitre
        let image = NSImage(systemSymbolName: symbole, accessibilityDescription: nil)?
            .withSymbolConfiguration(.init(hierarchicalColor: couleur))
        image?.isTemplate = false
        item.image = image
        if let libelle, actionVisible { item.badge = NSMenuItemBadge(string: t(libelle)) }
        item.toolTip = [aide, libelle.map { t($0) }].compactMap { $0 }.joined(separator: "\n")
        return item
    }

    private func element(_ titre: String, _ action: Selector, touche: String = "") -> NSMenuItem {
        let item = NSMenuItem(title: titre, action: action, keyEquivalent: touche)
        item.target = self
        return item
    }

    private func destination() -> String {
        // La pastille : un libellé ET une forme (● liée, ○ hors ligne, ◌ vérification), jamais la couleur seule.
        let pastille = Texte.pastille(etatLiaison(), langue)
        guard let liaison else { return "Memoglyph · \(pastille)" }
        let hote = liaison.adresse.host ?? ""
        let lieu = ["127.0.0.1", "localhost", "::1"].contains(hote) ? t(.destinationLocale) : hote
        let projet = projets.first { $0.id == projetChoisi }.map { Texte.nomDeProjet($0.nom, kind: $0.kind, langue) }
            ?? t(.destinationProjetParDefaut)
        return "Memoglyph · \(lieu) · \(projet)"
    }

    private func commandesEnregistrement() -> [NSMenuItem] {
        let item = NSMenuItem(title: t(.menuEnregistrer), action: nil, keyEquivalent: "")
        item.image = NSImage(systemSymbolName: "mic", accessibilityDescription: nil)
        let sous = NSMenu()
        item.submenu = sous
        do {
            let processus = try ProcessusAudio.lister()
            let applications = NSWorkspace.shared.runningApplications
            let ouvertes = applications.filter { $0.activationPolicy == .regular }
                .compactMap { app in app.bundleIdentifier.map { ($0, app.localizedName ?? $0) } }
            let visio = ChoixVisio.menu(processus, applications: ouvertes)
            let replay = ChoixReplay.candidats(processus, applications: applications.compactMap { app in
                app.bundleIdentifier.map { ($0, app.localizedName ?? $0) }
            })
            let raccourcis = visio.appels.map { appel in
                let ligne = ligneVisio(appel)
                ligne.title = t(.menuEnregistrerAppel, ["nom": ChoixVisio.nom(appel, langue)])
                ligne.subtitle = t(.menuAppelEnCours)
                ligne.image = NSImage(systemSymbolName: "mic.fill", accessibilityDescription: nil)
                return ligne
            }
            if !raccourcis.isEmpty { item.title = t(.menuAutreCapture) }
            sous.addItem(.sectionHeader(title: t(.menuGroupeAppel)))
            for appel in visio.appels + visio.applications { sous.addItem(ligneVisio(appel)) }
            if visio.appels.isEmpty && visio.applications.isEmpty {
                sous.addItem(NSMenuItem(title: ChoixVisio.aucunAppel(langue), action: nil, keyEquivalent: ""))
            }
            sous.addItem(.separator())
            sous.addItem(.sectionHeader(title: t(.menuGroupeVideo)))
            for (candidat, nom) in zip(replay, titresDesProcessus(replay.map(\.nom))) {
                let ligne = element(nom, #selector(demarrerReplay))
                ligne.representedObject = candidat.processus.pid
                sous.addItem(ligne)
            }
            if replay.isEmpty {
                sous.addItem(NSMenuItem(title: t(.menuRienNeJoue), action: nil, keyEquivalent: ""))
            }
            sous.addItem(.separator())
            let tout = element(t(.menuToutLeSon), #selector(demarrerToutLeSon))
            tout.subtitle = t(.menuToutLeSonAide)
            sous.addItem(tout)
            if !visio.autres.isEmpty {
                let autres = NSMenuItem(title: t(.menuAutresApplications), action: nil, keyEquivalent: "")
                let liste = NSMenu()
                for processus in visio.autres { liste.addItem(ligneVisio(processus)) }
                autres.submenu = liste
                sous.addItem(autres)
            }
            return raccourcis + [item]
        } catch {
            sous.addItem(NSMenuItem(title: t(.menuListeImpossible, ["detail": "\(error)"]), action: nil, keyEquivalent: ""))
            return [item]
        }
    }

    private func ligneVisio(_ l: LigneVisio) -> NSMenuItem {
        let ligne = element(l.libelle(langue), #selector(demarrerVisio))
        ligne.representedObject = [l.cible, ChoixVisio.nom(l, langue)]
        return ligne
    }

    private func titresDesProcessus(_ noms: [String]) -> [String] {
        var occurrences: [String: Int] = [:]
        return noms.map { nom in
            let rang = occurrences[nom, default: 0] + 1
            occurrences[nom] = rang
            return rang == 1 ? nom : "\(nom) (\(rang))"
        }
    }

    private func sousMenuReglages() -> NSMenuItem {
        let item = NSMenuItem(title: t(.menuReglages), action: nil, keyEquivalent: "")
        let sous = NSMenu()
        sous.addItem(element(t(liaison == nil ? .menuRelier : .menuChangerLiaison), #selector(relier)))
        if liaison != nil { sous.addItem(element(t(.menuOublier), #selector(oublierLaLiaison))) }
        sous.addItem(element(t(.menuOuvrirDossier), #selector(ouvrirDossier)))
        let notifications = element(t(.menuNotifications), #selector(reglerNotifications))
        notifications.subtitle = t(autorisationNotification.libelle)
        sous.addItem(notifications)
        item.submenu = sous
        return item
    }

    /// Le projet d'envoi : ceux du compte ; le compagnon n'en crée jamais.
    private func sousMenuProjet() -> NSMenuItem {
        let item = NSMenuItem(title: t(.menuProjetEnvoi), action: nil, keyEquivalent: "")
        let choisi = projets.first { $0.id == projetChoisi }
        let nom = choisi.map { Texte.nomDeProjet($0.nom, kind: $0.kind, langue) } ?? t(.projetNonClasse)
        item.badge = NSMenuItemBadge(string: nom)
        let sous = NSMenu()
        let defaut = element(t(.menuProjetParDefaut), #selector(choisirProjet))
        defaut.state = projetChoisi == nil ? .on : .off
        sous.addItem(defaut)
        for p in projets {
            let ligne = element(Texte.nomDeProjet(p.nom, kind: p.kind, langue), #selector(choisirProjet))
            ligne.representedObject = p.id
            ligne.state = projetChoisi == p.id ? .on : .off
            sous.addItem(ligne)
        }
        item.submenu = sous
        item.isEnabled = liaison != nil
        return item
    }

    @objc private func demarrerVisio(_ item: NSMenuItem) {
        guard let choix = item.representedObject as? [String], choix.count == 2 else { return }
        demander(nom: choix[1], visio: true) { [weak self] in
            self?.demarrer(nom: choix[1], visio: true, suivi: nil) {
                ProcessusDecrit.choisir(.identifiant(choix[0]), parmi: $0)
            }
        }
    }

    /// Tout le son du Mac et le micro : un tap global qui exclut le compagnon lui-même.
    @objc private func demarrerToutLeSon() {
        let nom = t(.menuToutLeSon)
        demander(nom: nom, visio: true) { [weak self] in
            self?.demarrer(nom: nom, visio: true, suivi: nil, global: true) {
                ChoixVisio.exclusDuTout($0, pid: getpid())
            }
        }
    }

    @objc private func demarrerReplay(_ item: NSMenuItem) {
        guard let pid = item.representedObject as? Int32 else { return }
        let nom = item.title
        demander(nom: nom, visio: false) { [weak self] in self?.lancerReplay(pid: pid, nom: nom) }
    }

    private func lancerReplay(pid: Int32, nom: String) {
        let suivi = (try? ProcessusAudio.lister())?.first { $0.pid == pid }
        demarrer(nom: nom, visio: false, suivi: suivi) { $0.filter { $0.pid == pid } }
    }

    /// Le processus suivi a disparu : arrêter (la capture part comme les autres), puis
    /// reprendre sur celui que l'utilisateur a choisi, sans redemander la confirmation.
    @objc private func reprendre(_ item: NSMenuItem) {
        guard let pid = item.representedObject as? Int32, let p = remplacants.first(where: { $0.pid == pid }) else { return }
        arreter(inviterAuxNotifications: false)
        lancerReplay(pid: p.pid, nom: p.nom)
    }

    @objc private func arreterDepuisMenu() { arreter() }
    @objc private func choisirProjet(_ item: NSMenuItem) { projetChoisi = item.representedObject as? String }
    @objc private func ouvrirReunions() {
        guard let liaison else { return relier() }
        NSWorkspace.shared.open(ClientMemoglyph.lien(adresse: liaison.adresse, projet: nil))
    }
    @objc private func ouvrirDossier() {
        try? FileManager.default.createDirectory(at: Compagnon.dossier, withIntermediateDirectories: true)
        NSWorkspace.shared.open(Compagnon.dossier)
    }
    @objc private func agirSurCapture(_ item: NSMenuItem) {
        guard let action = item.representedObject as? ActionCapture else { return }
        switch action {
        case .ouvrir(let projet, let reunion):
            guard let liaison else { return }
            NSWorkspace.shared.open(ClientMemoglyph.lien(adresse: liaison.adresse, projet: projet, reunion: reunion))
        case .suivre:
            guard let liaison else { return }
            NSWorkspace.shared.open(ClientMemoglyph.lienSuivre(adresse: liaison.adresse))
        case .renvoyer(let fichier):
            guard let capture = file.captures.first(where: { $0.fichier == fichier }) else { return }
            guard liaison != nil else { return relier() }
            renvois[fichier] = nil
            envoyer(capture)
        case .montrer(let fichier):
            guard URL(fileURLWithPath: fichier).lastPathComponent == fichier else { return }
            NSWorkspace.shared.activateFileViewerSelecting([Compagnon.dossier.appendingPathComponent(fichier)])
        }
    }
    @objc private func ligneSansAction() {}
    /// Retire l'adresse et le jeton du trousseau (le service de CE compagnon : celui de l'essai reste à part).
    @objc private func oublierLaLiaison() {
        Trousseau.oublier()
        UserDefaults.standard.set(UUID().uuidString, forKey: Self.cleLiaisonNotification)
        liaison = nil
        joignable = nil
        liaisonRefusee = false
        projets = []
        reinitialiserSuivi()
    }
    @objc private func quitter() { NSApp.terminate(nil) }

    @objc private func reglerNotifications() {
        notifications?.actualiser { [weak self] autorisation in
            guard let self else { return }
            if autorisation == .aActiver { self.expliquerNotifications() }
            else { self.notifications?.ouvrirReglages() }
        }
    }

    private func proposerNotificationsApresCapture() {
        notifications?.actualiser { [weak self] autorisation in
            guard let self, autorisation == .aActiver,
                  !UserDefaults.standard.bool(forKey: Self.cleInvitation) else { return }
            UserDefaults.standard.set(true, forKey: Self.cleInvitation)
            self.expliquerNotifications()
        }
    }

    private func expliquerNotifications() {
        UserDefaults.standard.set(true, forKey: Self.cleInvitation)
        if confirmer(t(.dlgNotificationsTitre), t(.dlgNotificationsTexte), t(.dlgContinuer), annuler: t(.dlgPlusTard)) {
            notifications?.demander()
        }
    }

    // MARK: - Démarrer

    private func demander(nom: String, visio: Bool, puis: @escaping () -> Void) {
        let rappels = Rappels.auDemarrage(visio: visio, langue) + [t(.rappelDestination, ["lieu": destination()])]
        guard confirmer(t(.dlgDemarrerTitre, ["nom": nom, "mode": visio ? "Visio" : "Replay"]),
                        rappels.map { "• " + $0 }.joined(separator: "\n"), t(.dlgDemarrer)) else { return }
        guard visio else { return puis() }
        // La demande d'autorisation peut attendre une réponse : hors de la file principale.
        DispatchQueue.global().async {
            let autorisation = Autorisations.micro(attente: 60)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    switch autorisation {
                    case .accordee:
                        puis()
                    case .refusee:
                        self.informer(self.t(.dlgMicroRefuseTitre), self.t(.dlgMicroRefuse))
                    case .enAttente:
                        self.informer(self.t(.dlgMicroAttenteTitre), self.t(.dlgMicroAttente))
                    }
                }
            }
        }
    }

    /// `viser` rend les processus captés ; en `global`, ceux que le tap de tout le son exclut.
    private func demarrer(nom: String, visio: Bool, suivi: ProcessusDecrit?, global: Bool = false,
                          viser: ([ProcessusDecrit]) -> [ProcessusDecrit]) {
        let vises: [ProcessusDecrit]
        do {
            vises = viser(try ProcessusAudio.lister())
            try FileManager.default.createDirectory(at: Compagnon.dossier, withIntermediateDirectories: true)
        } catch {
            return informer(t(.dlgCaptureImpossible), "\(error)")
        }
        guard global || !vises.isEmpty else {
            return informer(t(.dlgPlusAudioTitre, ["nom": nom]), t(.dlgPlusAudio))
        }
        let fichier = Compagnon.dossier.appendingPathComponent(NomCapture.fichier(visio: visio, debut: Date()))
        let moniteur = Moniteur(peripherique: visio ? Enregistreur.microParDefaut() : nil)
        let enregistreur = Enregistreur(processus: vises.map(\.objet), micro: visio, sortie: fichier, global: global)
        enregistreur.surTampon = { micro, systeme, duree in moniteur.recevoir(micro: micro, systeme: systeme, duree: duree) }
        // C6 : une erreur d'écriture arrête la capture tout de suite ; `arreter` la montre.
        enregistreur.surErreur = { [weak self] _ in
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.arreter() } }
        }
        do {
            try enregistreur.demarrer()
        } catch {
            return informer(t(.dlgCaptureImpossible), "\(error)")
        }
        self.enregistreur = enregistreur
        self.moniteur = moniteur
        enCours = (nom, visio, fichier, suivi)
        remplacants = []
        disparuSignale = false
        etat = .enregistrement(debut: maintenant())
        relevesDepuisPeripherique = 0
        pastille.montrer(micro: visio, cible: nom)
        dessinerIcone()
        minuterie = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.relever() }
        }
    }

    /// Dix fois par seconde : niveaux et alertes. Une fois par seconde : le micro par défaut
    /// en Visio, le processus suivi en Replay.
    private func relever() {
        guard let moniteur, let enCours else { return }
        let releve = moniteur.relever()
        pastille.afficher(temps: etat.temps(maintenant: maintenant()), micro: releve.micro, systeme: releve.systeme)
        releve.alertes.forEach(pastille.signaler)
        relevesDepuisPeripherique += 1
        guard relevesDepuisPeripherique >= 10 else { return }
        relevesDepuisPeripherique = 0
        if enCours.visio {
            moniteur.noterPeripherique(Enregistreur.microParDefaut())
        } else if let suivi = enCours.suivi, let liste = try? ProcessusAudio.lister(),
                  let nouveaux = ChoixReplay.remplacants(de: suivi, parmi: liste) {
            // Une alerte à la disparition ; les remplaçants, eux, se mettent à jour dans le menu.
            if !disparuSignale { pastille.signaler(.processusDisparu) }
            disparuSignale = true
            remplacants = nouveaux
        }
    }

    // MARK: - Arrêter

    private func arreter(inviterAuxNotifications: Bool = true) {
        guard let enregistreur, let enCours else { return }
        minuterie?.invalidate()
        minuterie = nil
        pastille.cacher()
        etat = .cachee
        self.enregistreur = nil
        moniteur = nil
        self.enCours = nil
        remplacants = []
        dessinerIcone()
        let bilan: Enregistreur.Bilan
        do {
            bilan = try enregistreur.arreter()
        } catch {
            return informer(t(.dlgArretErreurTitre),
                            t(.dlgArretErreur, ["detail": "\(error)", "chemin": enCours.fichier.path]),
                            fichier: enCours.fichier)
        }
        let duree = String(format: "%.0f s", bilan.duree)
        // Un canal entièrement nul n'est pas un enregistrement réussi (voir memoglyph-capture) :
        // il n'est pas envoyé.
        if bilan.creteSysteme == 0 {
            file.noter(.muette, pour: enCours.fichier.lastPathComponent)
            enregistrerFile()
            return informer(t(.dlgMuetTitre, ["nom": enCours.cible]), t(.dlgMuet, ["duree": duree]),
                            fichier: enCours.fichier)
        }
        if let creteMicro = bilan.creteMicro, creteMicro == 0 {
            return informer(t(.dlgMicroMuetTitre), t(.dlgMicroMuet, ["duree": duree]), fichier: enCours.fichier)
        }
        let capture = Capture(fichier: enCours.fichier.lastPathComponent, visio: enCours.visio,
                              application: enCours.suivi?.nom ?? enCours.cible)
        mettreEnFile(capture)
        envoyer(capture)
        dessinerIcone()
        if inviterAuxNotifications { proposerNotificationsApresCapture() }
    }

    // MARK: - Memoglyph

    /// Santé, projets et captures du compte, au lancement et à l'ouverture du menu.
    private func rafraichir() {
        guard let liaison else { joignable = nil; projets = []; return }
        let generation = generationLiaison
        Liaison.sante(liaison.adresse) { ok in
            MainActor.assumeIsolated { if self.generationLiaison == generation { self.joignable = ok } }
        }
        Liaison.projets(liaison.adresse, jeton: liaison.jeton) { resultat in
            MainActor.assumeIsolated {
                guard self.generationLiaison == generation else { return }
                switch resultat {
                case .success(let liste): self.projets = liste
                case .failure(let e): if e.issue == .jetonRefuse { self.liaisonRefusee = true }
                }
            }
        }
        lireCaptures()
    }

    private func lireCaptures() {
        guard let liaison, !lectureCapturesEnCours else { return }
        releveCaptures?.cancel()
        lectureCapturesEnCours = true
        let generation = generationLiaison
        Liaison.comptes(liaison.adresse, jeton: liaison.jeton) { resultat in
            MainActor.assumeIsolated {
                guard self.generationLiaison == generation else { return }
                self.lectureCapturesEnCours = false
                defer { self.dessinerIcone() }
                switch resultat {
                case .success(let comptes):
                    self.comptes = comptes
                    self.liaisonRefusee = false
                    self.annoncerTranscripts(comptes.captures)
                    // La projection du serveur devient la seule source pour ces travaux, même si leur
                    // réunion sort ensuite de l'historique ou devient indisponible.
                    let ids = Set(comptes.captures.filter { $0.capture != nil }.map(\.id))
                    for (fichier, travail) in self.suivis where ids.contains(travail) {
                        self.suivis[fichier] = nil
                        self.etats[fichier] = nil
                        self.pretes[fichier] = nil
                    }
                    self.programmerReleveCaptures(apres: 3)
                case .failure(let erreur):
                    if erreur.issue == .jetonRefuse {
                        self.reinitialiserSuivi()
                        self.liaisonRefusee = true
                    } else {
                        self.programmerReleveCaptures(apres: 15)
                    }
                }
            }
        }
    }

    private func annoncerTranscripts(_ captures: [TraitementSuivi]) {
        guard !travauxANotifier.isEmpty else { return }
        let titres = Dictionary(lignesCaptures().compactMap { ligne in
            ligne.travail.map { ($0, ligne.titre) }
        }, uniquingKeysWith: { premier, _ in premier })
        for ligne in captures where travauxANotifier.contains(ligne.id) {
            switch ligne.capture {
            case .prete(let voixARefaire, _, let reunion, let projet)?:
                travauxANotifier.remove(ligne.id)
                if !voixARefaire, let titre = titres[ligne.id] {
                    notifications?.annoncer(travail: ligne.id, titre: titre, reunion: reunion, projet: projet,
                                             liaison: identifiantLiaisonNotification)
                }
            case .aRelancer?, .indisponible?: travauxANotifier.remove(ligne.id)
            default: break
            }
        }
    }

    private func programmerReleveCaptures(apres delai: TimeInterval) {
        let actifs = comptes?.captures.contains { ligne in
            switch ligne.capture {
            case .enAttente?, .transcription?, .prete(_, .redaction, _, _)?: return true
            default: return false
            }
        } ?? false
        let suivisActifs = suivis.keys.contains { fichier in
            switch etats[fichier] {
            case .recue?, .traitement?: return true
            default: return false
            }
        }
        guard actifs || suivisActifs else { return }
        let releve = DispatchWorkItem { [weak self] in
            MainActor.assumeIsolated { self?.lireCaptures() }
        }
        releveCaptures = releve
        DispatchQueue.main.asyncAfter(deadline: .now() + delai, execute: releve)
    }

    private func reinitialiserSuivi() {
        generationLiaison += 1
        lectureCapturesEnCours = false
        releveCaptures?.cancel()
        releveCaptures = nil
        comptes = nil
        suivis = [:]
        pretes = [:]
        travauxANotifier.removeAll()
        let enFile = Set(file.captures.map(\.fichier))
        etats = etats.filter { enFile.contains($0.key) }
    }

    @objc private func relier() {
        let adresse = NSTextField(string: liaison?.adresse.absoluteString ?? "http://127.0.0.1:8770")
        let jeton = NSSecureTextField(string: "")
        jeton.placeholderString = "mgj_…"
        for champ in [adresse, jeton] { champ.widthAnchor.constraint(equalToConstant: 300).isActive = true }
        let pile = NSStackView(views: [NSTextField(labelWithString: t(.dlgAdresse)), adresse,
                                       NSTextField(labelWithString: t(.dlgJeton)), jeton])
        pile.orientation = .vertical
        pile.alignment = .leading
        pile.frame = NSRect(x: 0, y: 0, width: 300, height: 110)
        let alerte = NSAlert()
        alerte.messageText = t(.dlgRelierTitre)
        alerte.informativeText = t(.dlgRelierTexte)
        alerte.accessoryView = pile
        alerte.addButton(withTitle: t(.dlgRelier))
        alerte.addButton(withTitle: t(.dlgAnnuler))
        if liaison != nil { alerte.addButton(withTitle: t(.dlgOublier)) }
        NSApp.activate(ignoringOtherApps: true)
        alerte.window.initialFirstResponder = jeton
        switch alerte.runModal() {
        case .alertFirstButtonReturn: break
        case .alertThirdButtonReturn: return oublierLaLiaison()
        default: return
        }
        guard let url = ClientMemoglyph.adresse(adresse.stringValue) else {
            return informer(t(.dlgAdresseInvalideTitre), t(.dlgAdresseInvalide))
        }
        let secret = jeton.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        guard ClientMemoglyph.jetonValide(secret) else {
            return informer(t(.dlgJetonInvalideTitre), t(.dlgJetonInvalide))
        }
        // Le jeton n'est rangé qu'après avoir ouvert la liste des projets du compte.
        Liaison.projets(url, jeton: secret) { resultat in
            MainActor.assumeIsolated {
                switch resultat {
                case .failure(let e):
                    self.informer(self.t(.dlgLiaisonRefusee), Texte.raison(e.issue, self.langue))
                case .success(let liste):
                    let statut = Trousseau.ecrire(adresse: url, jeton: secret)
                    guard statut == errSecSuccess else {
                        return self.informer(self.t(.dlgTrousseauTitre), Trousseau.message(statut))
                    }
                    self.reinitialiserSuivi()
                    UserDefaults.standard.set(UUID().uuidString, forKey: Self.cleLiaisonNotification)
                    self.liaison = (url, secret)
                    self.liaisonRefusee = false
                    self.projets = liste
                    self.joignable = true
                    if let choisi = self.projetChoisi, !liste.contains(where: { $0.id == choisi }) { self.projetChoisi = nil }
                    self.rafraichir()
                    self.renvoyer()
                }
            }
        }
    }

    /// Chaque capture de la file repart (une seule fois à la fois : `envoyer` ignore celle qui part déjà).
    private func renvoyer() { file.captures.forEach { envoyer($0) } }

    private func mettreEnFile(_ capture: Capture) {
        file.ajouter(capture)
        enregistrerFile()
    }

    private func enregistrerFile() {
        try? FileManager.default.createDirectory(at: Compagnon.dossier, withIntermediateDirectories: true)
        try? file.donnees().write(to: Compagnon.fichierFile, options: .atomic)
    }

    /// Envoie une capture et suit son travail. Elle ne quitte la file qu'une fois reçue. Refusée faute de
    /// place ou injoignable, elle repart seule (`Renvoi.decider`) ; jamais perdue : même après le dernier
    /// essai elle reste dans la file, et le menu le dit en une phrase.
    private func envoyer(_ capture: Capture) {
        guard let liaison else { etats[capture.fichier] = .sansLiaison; return }
        if case .envoi? = etats[capture.fichier] { return }
        minuteries.removeValue(forKey: capture.fichier)?.cancel()
        etats[capture.fichier] = .envoi
        let projet = projetChoisi
        let generation = generationLiaison
        Liaison.envoyer(capture, dossier: Compagnon.dossier, projet: projet,
                        adresse: liaison.adresse, jeton: liaison.jeton) { issue in
            MainActor.assumeIsolated {
                guard self.generationLiaison == generation else {
                    // L'envoi a pu aboutir entre-temps. Ne pas l'expédier une seconde fois.
                    self.etats[capture.fichier] = nil
                    if Renvoi.decider(issue, renvoisFaits: 0) == .envoyee {
                        self.file.retirer(capture.fichier)
                        self.enregistrerFile()
                    } else {
                        self.etats[capture.fichier] = .nonEnvoyee(issue)
                    }
                    return
                }
                self.apresEnvoi(capture, issue: issue, projet: projet)
            }
        }
    }

    private func apresEnvoi(_ capture: Capture, issue: Issue, projet: String?) {
        defer { dessinerIcone() }
        let fichier = capture.fichier
        switch Renvoi.decider(issue, renvoisFaits: renvois[fichier] ?? 0) {
        case .envoyee:
            file.retirer(fichier)
            enregistrerFile()
            renvois[fichier] = nil
            switch issue {
            case .accepte(let travail):
                commencerSuivi(travail, fichier: fichier, projet: projet)
            case .dejaRecue(let reunion, let travail, let meetingId, let projetReunion):
                // Le serveur l'avait déjà : pas de seconde réunion.
                if reunion != nil {
                    pretes[fichier] = (projetReunion ?? projet, meetingId)
                    etats[fichier] = .prete(avertissements: 0)
                } else if let travail {
                    commencerSuivi(travail, fichier: fichier, projet: projet)
                }
            default:
                break
            }
            rafraichir()
        case .reessayer(let apres, let cause):
            let fait = renvois[fichier] ?? 0
            renvois[fichier] = fait + 1
            etats[fichier] = .attente(essai: fait + 1, dans: apres, cause: cause)
            rafraichir()   // le nombre de traitements en cours, pour « en attente : N »
            let travail = DispatchWorkItem { [weak self] in
                MainActor.assumeIsolated {
                    guard let self else { return }
                    self.minuteries[fichier] = nil
                    if case .attente? = self.etats[fichier] { self.envoyer(capture) }
                }
            }
            minuteries[fichier] = travail
            DispatchQueue.main.asyncAfter(deadline: .now() + apres, execute: travail)
        case .abandonner(let raison):
            if case .audioTropCourt(let minimum, let duree) = raison {
                file.noter(.tropCourte(minimum: minimum, duree: duree), pour: fichier)
                enregistrerFile()
                etats[fichier] = nil
                renvois[fichier] = nil
            } else {
                etats[fichier] = .nonEnvoyee(raison)
                if raison == .jetonRefuse { liaisonRefusee = true }
            }
        }
    }

    private func commencerSuivi(_ travail: String, fichier: String, projet: String?) {
        etats[fichier] = .recue
        suivis[fichier] = travail
        travauxANotifier.insert(travail)
        suivre(travail, fichier: fichier, projet: projet)
    }

    private func suivre(_ travail: String, fichier: String, projet: String?) {
        guard let liaison, suivis[fichier] == travail else { return }
        Liaison.travail(travail, adresse: liaison.adresse, jeton: liaison.jeton) { etat in
            MainActor.assumeIsolated {
                guard self.suivis[fichier] == travail else { return }
                switch etat {
                case .enCours(let progression, _, let code, let enAttente, _):
                    self.etats[fichier] = .traitement(progression: progression, code: code, enAttente: enAttente)
                    DispatchQueue.main.asyncAfter(deadline: .now() + 3) {
                        MainActor.assumeIsolated { self.suivre(travail, fichier: fichier, projet: projet) }
                    }
                case .fini(_, let avertissements, let meetingId, let projetReunion, _):
                    self.etats[fichier] = .prete(avertissements: avertissements.count)
                    self.pretes[fichier] = (projetReunion ?? projet, meetingId)
                    self.lireCaptures()
                case .echec(let raison):
                    self.etats[fichier] = .echecTraitement(raison)
                    self.travauxANotifier.remove(travail)
                case .perdu(let issue):
                    self.etats[fichier] = .suiviInterrompu(issue)
                    if issue == .jetonRefuse { self.liaisonRefusee = true }
                }
            }
        }
    }

    // MARK: - Outils

    private func maintenant() -> Double { Date().timeIntervalSinceReferenceDate }

    private func dessinerIcone() {
        let actif = enregistreur != nil
        let symbole: String
        let description: String
        let couleur: NSColor?
        if actif {
            symbole = "record.circle.fill"
            description = t(.menuEnregistrement)
            couleur = .systemRed
        } else if let indication = indicationCaptures() {
            symbole = indication.symbole
            description = t(indication.libelle)
            couleur = indication.couleur
        } else {
            symbole = "waveform.circle"
            description = "Memoglyph"
            couleur = nil
        }
        icone?.button?.image = NSImage(systemSymbolName: symbole, accessibilityDescription: description)
        icone?.button?.contentTintColor = couleur
    }

    private func indicationCaptures() -> (symbole: String, libelle: Cle, couleur: NSColor)? {
        let distants = comptes?.captures.compactMap(\.capture) ?? []
        let incidentDistant = distants.contains { etat in
            switch etat {
            case .aRelancer, .prete(true, _, _, _), .prete(_, .aRefaire, _, _): return true
            default: return false
            }
        }
        let incidentLocal = etats.values.contains { etat in
            switch etat {
            case .sansLiaison, .nonEnvoyee, .echecTraitement, .suiviInterrompu: return true
            default: return false
            }
        }
        if incidentDistant || incidentLocal || file.refus?.isEmpty == false || joignable == false && !file.captures.isEmpty {
            return ("exclamationmark.circle", .menuCapturesAReprendre, .systemOrange)
        }
        if !file.captures.isEmpty || distants.contains(where: { etat in
            switch etat {
            case .enAttente, .transcription, .prete(_, .redaction, _, _): return true
            default: return false
            }
        }) {
            return ("clock", .menuCaptureEnCours, .systemBlue)
        }
        if distants.contains(where: { if case .prete = $0 { return true }; return false }) {
            return ("checkmark.circle", .menuCaptureALire, .systemGreen)
        }
        return nil
    }

    private func confirmer(_ titre: String, _ texte: String, _ bouton: String, annuler: String? = nil) -> Bool {
        let alerte = NSAlert()
        alerte.messageText = titre
        alerte.informativeText = texte
        alerte.addButton(withTitle: bouton)
        alerte.addButton(withTitle: annuler ?? t(.dlgAnnuler))
        NSApp.activate(ignoringOtherApps: true)
        return alerte.runModal() == .alertFirstButtonReturn
    }

    private func informer(_ titre: String, _ texte: String, fichier: URL? = nil) {
        let alerte = NSAlert()
        alerte.messageText = titre
        alerte.informativeText = texte
        alerte.addButton(withTitle: t(.dlgOK))
        if fichier != nil { alerte.addButton(withTitle: t(.dlgFinder)) }
        NSApp.activate(ignoringOtherApps: true)
        if alerte.runModal() == .alertSecondButtonReturn, let fichier {
            NSWorkspace.shared.activateFileViewerSelecting([fichier])
        }
    }
}
