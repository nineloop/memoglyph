"""Le compte rendu local passe par Inkling dans le processus, et le rend à la fin, même en échec."""

import pytest

from core import compte_rendu as cr, docid, library, llm, report, semantic, sensitivity


@pytest.fixture
def source(tmp_path, monkeypatch):
    chemin = tmp_path / "source.md"
    chemin.write_text("Source", encoding="utf-8")
    meta = {"id": docid.nouveau(), "meeting_id": docid.nouveau(), "project_id": docid.nouveau(),
            "title": "Budget de la plateforme", "language": "fr"}
    body = "## Transcript\n\nCamille [00:04] Le budget de la plateforme est validé."
    monkeypatch.setattr(library, "get_transcript", lambda _nom: {"meta": meta, "body": body})
    monkeypatch.setattr(library, "transcript_path", lambda _nom: chemin)
    monkeypatch.setattr(library, "sync_file", lambda _chemin: None)
    monkeypatch.setattr(library, "sensibilite_effective", lambda *a: sensitivity.ULTRA_CONFIDENTIEL)
    monkeypatch.setattr(library, "ecrire_champ_meta", lambda *a: None)
    monkeypatch.setattr(semantic, "index_name", lambda _nom: None)
    monkeypatch.setattr(library, "envoi_du_document",
                        lambda *a: sensitivity.Envoi(sensitivity.ULTRA_CONFIDENTIEL, None))
    monkeypatch.setattr(report, "classify_genre", lambda *a, **k: "generique")
    return chemin


@pytest.fixture
def journal(monkeypatch):
    evenements = []
    monkeypatch.setattr(llm, "unload", lambda fournisseur="mlx": evenements.append(("rendu", fournisseur)) or True)
    return evenements


def _donnees():
    g = cr.charger_gabarit("generique")
    d = {r.id: [] for r in g.rubriques}
    d["resume"] = "Le budget de la plateforme est validé."
    d[g.rubriques[0].id] = [{"horodatage": "00:00:04", "texte": d["resume"]}]
    return d


def test_le_local_ecrit_avec_inkling_puis_le_rend(source, journal, monkeypatch):
    def generer(_systeme, _transcription, **options):
        journal.append(("ecrit", options["provider"], options["model"]))
        return _donnees()

    monkeypatch.setattr(llm, "chat_json", generer)
    resultat = report.generate_report(source.name, provider="mlx")

    assert journal == [("rendu", "mlx"), ("ecrit", "inkling", llm.modele_servi("inkling")), ("rendu", "inkling")]
    contenu = (source.parent / resultat["name"]).read_text(encoding="utf-8")
    meta, _ = library._split_frontmatter(contenu)
    assert meta["model"] == llm.modele_servi("inkling")


def test_inkling_est_rendu_meme_quand_la_redaction_echoue(source, journal, monkeypatch):
    def generer(*_a, **_k):
        raise llm.LLMMalformedOutputError("coupé", brut='{"resume": "Le bu', finish_reason="length")

    monkeypatch.setattr(llm, "chat_json", generer)
    with pytest.raises(cr.SortieTronquee):
        report.generate_report(source.name, provider="mlx")
    assert journal[-1] == ("rendu", "inkling")


def test_le_contexte_local_est_celui_d_inkling(source, journal, monkeypatch):
    from core import config
    vus = {}

    def compter(systeme, utilisateur, schema, *, provider):
        vus["provider"] = provider
        return 1000

    monkeypatch.setattr(llm, "compter_invite_json", compter)
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: _donnees())
    resultat = report.generate_report(source.name, provider="mlx")
    assert vus["provider"] == "inkling"
    assert config.INKLING_NUM_CTX == 98304
    assert resultat["generation"]["jetons_invite"] == 1000


def test_un_fournisseur_en_ligne_ne_touche_pas_inkling(source, journal, monkeypatch):
    monkeypatch.setattr(sensitivity, "_resolveur", sensitivity._jamais)
    with pytest.raises(sensitivity.EnvoiRefuse):
        report.generate_report(source.name, provider="mistral")
    assert ("rendu", "inkling") not in journal
