import AppKit
import CaptureCore
import UserNotifications

enum AutorisationNotification: Equatable {
    case aActiver, activee, desactivee

    var libelle: Cle {
        switch self {
        case .aActiver: return .notificationsAActiver
        case .activee: return .notificationsActivees
        case .desactivee: return .notificationsDesactivees
        }
    }
}

@MainActor
final class NotificationsCapture: NSObject, UNUserNotificationCenterDelegate {
    private let centre: UNUserNotificationCenter
    private let langue: Langue
    private let ouvrir: (String, String, String) -> Void
    private(set) var autorisation = AutorisationNotification.aActiver

    init?(langue: Langue, ouvrir: @escaping (String, String, String) -> Void) {
        guard Bundle.main.bundleURL.pathExtension == "app" else { return nil }
        self.centre = .current()
        self.langue = langue
        self.ouvrir = ouvrir
        super.init()
        centre.delegate = self
        let action = UNNotificationAction(identifier: "ouvrir", title: Texte.phrase(.menuOuvrir, langue), options: [.foreground])
        centre.setNotificationCategories([UNNotificationCategory(identifier: "transcript", actions: [action],
                                                                  intentIdentifiers: [])])
    }

    func actualiser(_ fin: ((AutorisationNotification) -> Void)? = nil) {
        centre.getNotificationSettings { [weak self] reglages in
            let etat: AutorisationNotification
            switch reglages.authorizationStatus {
            case .notDetermined: etat = .aActiver
            case .authorized, .provisional: etat = .activee
            default: etat = .desactivee
            }
            DispatchQueue.main.async {
                self?.autorisation = etat
                fin?(etat)
            }
        }
    }

    func demander() {
        centre.requestAuthorization(options: [.alert]) { [weak self] _, _ in
            DispatchQueue.main.async { self?.actualiser() }
        }
    }

    func ouvrirReglages() {
        guard let id = Bundle.main.bundleIdentifier,
              var url = URLComponents(string: "x-apple.systempreferences:com.apple.Notifications-Settings.extension") else { return }
        url.queryItems = [URLQueryItem(name: "id", value: id)]
        if let cible = url.url { NSWorkspace.shared.open(cible) }
    }

    func annoncer(travail: String, titre: String, reunion: String, projet: String, liaison: String) {
        guard autorisation == .activee else { return }
        let contenu = Self.contenu(titre: titre, reunion: reunion, projet: projet, liaison: liaison, langue: langue)
        centre.add(UNNotificationRequest(identifier: travail, content: contenu, trigger: nil)) { _ in }
    }

    static func contenu(titre: String, reunion: String, projet: String, liaison: String,
                        langue: Langue) -> UNNotificationContent {
        let contenu = UNMutableNotificationContent()
        contenu.title = Texte.phrase(.captureTranscriptPret, langue)
        contenu.body = titre
        contenu.categoryIdentifier = "transcript"
        // Ces identifiants servent au clic. Le titre et l'état sont les seules informations affichées.
        contenu.userInfo = ["reunion": reunion, "projet": projet, "liaison": liaison]
        return contenu
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                            withCompletionHandler fin: @escaping (UNNotificationPresentationOptions) -> Void) {
        fin([.banner, .list])
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                            withCompletionHandler fin: @escaping () -> Void) {
        let info = response.notification.request.content.userInfo
        guard [UNNotificationDefaultActionIdentifier, "ouvrir"].contains(response.actionIdentifier),
              let reunion = info["reunion"] as? String, let projet = info["projet"] as? String,
              let liaison = info["liaison"] as? String else { return fin() }
        DispatchQueue.main.async {
            self.ouvrir(reunion, projet, liaison)
            fin()
        }
    }
}
