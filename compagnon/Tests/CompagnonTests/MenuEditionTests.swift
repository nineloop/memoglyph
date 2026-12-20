import AppKit
import CaptureCore
@testable import memoglyph_compagnon
import XCTest

final class MenuEditionTests: XCTestCase {
    @MainActor
    func testLeMenuEditionDeclareLesRaccourcisDeTexteDansLesDeuxLangues() async throws {
        let langues: [(Langue, String, [String])] = [
            (.fr, "Édition", ["Couper", "Copier", "Coller", "Tout sélectionner"]),
            (.en, "Edit", ["Cut", "Copy", "Paste", "Select All"]),
        ]
        for (langue, titre, commandes) in langues {
            let edition = try XCTUnwrap(menuPrincipal(langue).item(at: 1)?.submenu)
            XCTAssertEqual(edition.title, titre)
            XCTAssertEqual(edition.items.map(\.title), commandes)
            XCTAssertEqual(edition.items.map(\.keyEquivalent), ["x", "c", "v", "a"])
            XCTAssertEqual(edition.items.map(\.action), [
                #selector(NSText.cut(_:)), #selector(NSText.copy(_:)),
                #selector(NSText.paste(_:)), #selector(NSText.selectAll(_:)),
            ])
            for item in edition.items {
                XCTAssertEqual(item.keyEquivalentModifierMask, .command)
                XCTAssertNil(item.target)
            }
        }
    }
}
