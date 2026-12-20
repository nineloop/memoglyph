import CaptureCore
@testable import memoglyph_compagnon
import UserNotifications
import XCTest

final class NotificationsTests: XCTestCase {
    @MainActor
    func testLaNotificationAfficheSeulementLeTitreEtLEtat() async {
        let titres: [(Langue, String)] = [(.fr, "Transcript prêt"), (.en, "Transcript ready")]
        let fichiers = ["visio-2026-12-19-09h0000.wav", "visio-2026-12-19-11h0000.wav"]
        for (langue, etat) in titres {
            let titresDuMenu = Compagnon.titresCaptures(fichiers, langue)
            let contenu = NotificationsCapture.contenu(titre: titresDuMenu[0], reunion: "r1", projet: "p1",
                                                       liaison: "liaison-test", langue: langue)
            XCTAssertEqual(contenu.title, etat)
            XCTAssertEqual(contenu.body, Texte.titreCaptureLocale(fichiers[0], langue, avecHeure: true))
            XCTAssertNotEqual(contenu.body, titresDuMenu[1])
            XCTAssertTrue(contenu.subtitle.isEmpty)
            XCTAssertTrue(contenu.attachments.isEmpty)
            XCTAssertEqual(contenu.userInfo as? [String: String],
                           ["reunion": "r1", "projet": "p1", "liaison": "liaison-test"])
        }
    }
}
