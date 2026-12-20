"""Associe les octets reçus aux documents terminés, dans l'état privé du compte."""

from contextlib import closing

from . import auth


def enregistrer(compte_id: str, document_id: str, sha256: str) -> None:
    with closing(auth._connexion()) as connexion, connexion:
        connexion.execute(
            """INSERT INTO envois_termines (compte_id, document_id, sha256)
               VALUES (?, ?, ?)
               ON CONFLICT (compte_id, document_id) DO UPDATE SET sha256 = excluded.sha256""",
            (compte_id, document_id, sha256),
        )


def documents_termines(compte_id: str, sha256: str) -> list[str]:
    with closing(auth._connexion()) as connexion:
        return [
            ligne["document_id"]
            for ligne in connexion.execute(
                """SELECT document_id FROM envois_termines
                   WHERE compte_id = ? AND sha256 = ? ORDER BY rowid DESC""",
                (compte_id, sha256),
            )
        ]
