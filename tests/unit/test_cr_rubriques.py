"""Le gabarit de projet organise le rapport à partir de la seule transcription."""
from __future__ import annotations

from inspect import signature

from core import docid, ecl, library, llm, report, semantic
from core.experimental import app_report
from tests.compte_rendu.donnees import reponse_structuree


def test_le_compte_rendu_n_appelle_plus_l_ecl(monkeypatch, tmp_path) -> None:
    source = tmp_path / "projet.md"
    corps = ("## Transcript\n\n**Alice** [00:00:10] Nous retenons ce calendrier.\n"
             "**Bruno** [00:00:20] Alice, peux-tu envoyer le calendrier ? Je ne connais pas encore la date finale.\n")
    source.write_text("---\ntitle: Réunion de projet\n---\n\n" + corps, encoding="utf-8")
    meta = {"id": docid.nouveau(), "meeting_id": docid.nouveau(), "project_id": docid.nouveau(),
            "title": "Réunion de projet", "language": "fr"}
    appels: list[str] = []
    monkeypatch.setattr(library, "get_transcript", lambda _: {"meta": meta, "body": corps})
    monkeypatch.setattr(library, "transcript_path", lambda _: source)
    monkeypatch.setattr(library, "sync_file", lambda _: None)
    monkeypatch.setattr(semantic, "index_name", lambda _: None)
    monkeypatch.setattr(report, "classify_genre", lambda *a, **k: "projet")
    monkeypatch.setattr(ecl, "extraire", lambda *a, **k: appels.append("extraire") or {})
    monkeypatch.setattr(ecl, "lire_fichier", lambda *a, **k: appels.append("lire_fichier"))

    def generer(_systeme, invite, *, schema, **options):
        assert "[00:00:10] Alice : Nous retenons ce calendrier." in invite
        champs = reponse_structuree(schema)
        champs["decisions"] = [{"texte": "Nous retenons ce calendrier.", "horodatage": "00:00:10"}]
        champs["engagements"] = [{"qui": "Alice", "quoi": "Envoyer le calendrier.", "horodatage": "00:00:20"}]
        champs["questions_ouvertes"] = [{"texte": "Quelle est la date finale ?", "horodatage": "00:00:20"}]
        return champs

    monkeypatch.setattr(llm, "chat_json", generer)
    resultat = report.generate_report(source.name, provider="mlx")

    assert appels == []
    assert resultat["warnings"] is None
    sections = {ligne.removeprefix("## ") for ligne in resultat["content"].splitlines() if ligne.startswith("## ")}
    assert {"Décisions", "Actions", "Questions ouvertes"} <= sections
    assert "Fait de la réunion" not in resultat["content"]


def test_l_assemblage_n_a_plus_de_faits_de_l_ecl() -> None:
    assert "faits_ecl" not in signature(app_report._assembler_rapport_structure).parameters
    for nom in ("_actions_de_l_ecl", "_marque_ecl", "ECL_MARGE_S"):
        assert not hasattr(app_report, nom), nom
