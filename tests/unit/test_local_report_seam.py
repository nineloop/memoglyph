"""Routage, reprise et sensibilité sur la chaîne structurée."""
from __future__ import annotations

import re

import pytest

from core import docid, llm, report
from tests.compte_rendu.donnees import reponse_structuree
from core.experimental import app_report
from core.points_reprise import PointsReprise, RapportPrepare


# ---------- routage du seam ----------
def test_generate_report_route_le_local_vers_la_chaine_structuree(monkeypatch):
    appels = {}

    def _structure(name, **kw):
        appels["structure"] = name
        return {"name": "cr.md"}

    def _herite(*a, **k):
        appels["herite"] = True
        return {"name": "herite.md"}

    monkeypatch.setattr("core.llm.est_local", lambda p: True)
    monkeypatch.setattr(app_report, "make_structured_report", _structure)
    monkeypatch.setattr(report, "make_report", _herite)
    out = report.generate_report("m.md", provider="mlx")
    assert appels.get("structure") == "m.md" and "herite" not in appels
    assert out == {"name": "cr.md"}


def test_generate_report_route_le_cloud_vers_la_chaine_structuree(monkeypatch):
    # La chaîne structurée reçoit le fournisseur et la clé de la demande.
    appels = {}

    def _structure(name, **kw):
        appels["structure"] = name
        appels["provider"] = kw.get("provider")
        appels["cle"] = kw.get("mistral_api_key")
        return {"name": "cr.md"}

    def _herite(*a, **k):
        appels["herite"] = True
        return {"name": "herite.md"}

    monkeypatch.setattr("core.llm.est_local", lambda p: False)   # cloud
    monkeypatch.setattr(app_report, "make_structured_report", _structure)
    monkeypatch.setattr(report, "make_report", _herite)
    out = report.generate_report("m.md", provider="mistral", mistral_api_key="cle-demande-fictive")
    assert appels == {"structure": "m.md", "provider": "mistral", "cle": "cle-demande-fictive"}
    assert out == {"name": "cr.md"}


def test_make_report_herite_reste_disponible_en_repli():
    # Le legacy n'est PAS supprimé : il reste appelable (repli/référence).
    assert callable(report.make_report)


def test_un_compte_rendu_prepare_est_publie_sans_recalcul(tmp_path, monkeypatch):
    transcript = tmp_path / "transcript.md"
    transcript.write_text("Source", encoding="utf-8")
    points = {}
    reprise = PointsReprise(tmp_path, lambda point: points.update({point.etape: point}), points)
    identifiant = docid.nouveau()
    contenu = f"---\nid: {identifiant}\n---\n\nCompte rendu gardé"
    reprise.ecrire("rapport_prepare", RapportPrepare(id=identifiant, nom="cr.md", contenu=contenu,
                                                     genre="generique", generation={}))
    monkeypatch.setattr(app_report.library, "get_transcript", lambda _nom: {"meta": {}})
    monkeypatch.setattr(app_report.library, "transcript_path", lambda _nom: transcript)
    monkeypatch.setattr(app_report.library, "sync_file", lambda _chemin: None)
    monkeypatch.setattr(app_report.library, "ecrire_champ_meta", lambda *_args: None)
    monkeypatch.setattr(app_report.semantic, "index_name", lambda _nom: None)

    def pas_de_nouvel_appel(*_a, **_kw):
        raise AssertionError("Le compte rendu préparé ne doit pas rappeler le modèle")

    monkeypatch.setattr(llm, "chat_json", pas_de_nouvel_appel)
    resultat = report.generate_report(transcript.name, reprise=reprise)
    assert resultat["name"] == "cr.md"
    assert (tmp_path / "cr.md").read_text(encoding="utf-8") == contenu


@pytest.fixture
def produire_rapport(tmp_path, monkeypatch):
    def produire(meta):
        corps = "## Transcript\n\n[00:00:05] Le climat se réchauffe.\n"
        source = tmp_path / "m.md"
        source.write_text("---\ntitle: Réunion\n---\n\n" + corps, encoding="utf-8")
        meta = {"id": docid.nouveau(), "meeting_id": docid.nouveau(), "project_id": docid.nouveau(),
                "title": "Réunion", **meta}
        monkeypatch.setattr(app_report.library, "get_transcript", lambda _: {"meta": meta, "body": corps})
        monkeypatch.setattr(app_report.library, "transcript_path", lambda _: source)
        monkeypatch.setattr(app_report.library, "sync_file", lambda _: None)
        monkeypatch.setattr(app_report.semantic, "index_name", lambda _: None)
        monkeypatch.setattr(report, "classify_genre", lambda *a, **k: "generique")
        monkeypatch.setattr(llm, "chat_json", lambda *a, **k: reponse_structuree(k["schema"]))
        return report.generate_report(source.name, provider="mlx")["content"]

    return produire


def test_assemblage_herite_la_sensibilite_du_transcript(produire_rapport):
    contenu = produire_rapport({"sensitivity": "confidential"})
    assert re.search(r"^sensitivity: confidential$", contenu, re.M)


def test_assemblage_sensibilite_absente_retombe_sur_standard(produire_rapport):
    contenu = produire_rapport({})
    assert re.search(r"^sensitivity: standard$", contenu, re.M)


def test_l_audit_lit_les_marqueurs_memoglyph_du_cr():
    from core import report_citations

    ancien = ("---\ntype: report\nreport_engine: local_hybrid_v1\n---\n\n"
              "## Climat\n\n- Le climat se réchauffe. [source 00:00:05]\n\n"
              "<!-- memoglyph:evidence -->\n\n"
              "- Le climat se réchauffe.\n> [source 00:00:05] Le climat se réchauffe.\n\n"
              "<!-- memoglyph:generated-notices -->\n\n- Une réserve est signalée.\n")
    assert report_citations.EVIDENCE_MARKER in ancien
    inconnu = ancien.replace("<!-- memoglyph:", "<!-- autre:")
    transcript = "[00:00:05] Le climat se réchauffe.\n[00:01:10] Un point secondaire.\n"
    assert report_citations.audit(inconnu, transcript) != report_citations.audit(ancien, transcript)
