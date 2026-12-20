"""Répliques citables et levée de la réserve après publication du rapport."""
from __future__ import annotations

import pytest

from core import compte_rendu, docid, library, llm, report, writer_md
from core.experimental import app_report
from core.experimental.chunking import TranscriptNonCitable, transcript_lines, verifier_citable
from core.stt_base import Segment, Transcript
from tests.compte_rendu.donnees import reponse_structuree

pytestmark = pytest.mark.unit

TEXTES = ("On fixe le prix à vingt-cinq euros.", "Le budget reste à douze cinquante.",
          "Prochaine réunion jeudi.")


def _rendu(*, diarise: bool, horodatage: bool, locuteurs=("Speaker 1", "Speaker 2", None)) -> str:
    segments = [Segment(start=10.0 * i, end=10.0 * i + 5, text=texte,
                        speaker=locuteurs[i] if diarise else None)
                for i, texte in enumerate(TEXTES)]
    transcript = Transcript(segments=segments, full_text=" ".join(TEXTES), language="fr")
    contenu = writer_md.render_markdown(transcript, {"title": "Essai"},
                                        timestamps=horodatage, diarized=diarise)
    return contenu.split("\n---\n", 1)[1]


# ---------- A1 : tous les formats réellement écrits ----------

@pytest.mark.parametrize("diarise, locuteurs, attendus", [
    (True, ("Speaker 1", "Speaker 2", None), ["**Speaker 1**", "**Speaker 2**", "**Speaker ?**"]),
    (True, ("Alice", "Bruno Martin", "Speaker 3"), ["**Alice**", "**Bruno Martin**", "**Speaker 3**"]),
    (False, ("Speaker 1", "Speaker 2", None), ["", "", ""]),
])
def test_chaque_replique_horodatee_est_lue(diarise, locuteurs, attendus) -> None:
    corps = _rendu(diarise=diarise, horodatage=True, locuteurs=locuteurs)

    lignes, horodatages = transcript_lines(corps)

    assert horodatages == {"00:00:00", "00:00:10", "00:00:20"}
    assert len(lignes) == len(TEXTES)
    for ligne, prefixe, texte, ts in zip(lignes, attendus, TEXTES, sorted(horodatages)):
        assert ligne == (f"{prefixe} [{ts}] {texte}" if prefixe else f"[{ts}] {texte}")
    verifier_citable(corps)


@pytest.mark.parametrize("diarise", [True, False])
def test_un_transcript_sans_horodatage_est_refuse(diarise) -> None:
    corps = _rendu(diarise=diarise, horodatage=False)

    assert transcript_lines(corps) == ([], set())
    with pytest.raises(TranscriptNonCitable, match="horodatage"):
        verifier_citable(corps)


def test_le_bloc_de_profil_n_est_pas_pris_pour_une_replique() -> None:
    corps = ("# Essai\n\n## Profil\n\n**Thèmes :** prix · budget\n- [00:00:05] repère\n\n"
             "## Transcript\n\n[00:00:10] Seule réplique.\n")

    assert transcript_lines(corps)[0] == ["[00:00:10] Seule réplique."]


def test_le_cr_n_appelle_jamais_le_modele_sur_un_transcript_sans_horodatage(monkeypatch) -> None:
    corps = _rendu(diarise=False, horodatage=False)
    appels = []
    monkeypatch.setattr(app_report.library, "get_transcript",
                        lambda name: {"meta": _meta(), "body": corps})
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: appels.append("modèle"))
    monkeypatch.setattr(report, "classify_genre", lambda *a, **k: appels.append("genre"))

    with pytest.raises(compte_rendu.TranscriptNonCitable):
        report.generate_report("essai.md", provider="mlx")
    assert appels == []


def _meta():
    return {"id": docid.nouveau(), "meeting_id": docid.nouveau(), "project_id": docid.nouveau()}


# ---------- A2 : réserve durable dans le front-matter ----------

def test_un_champ_du_front_matter_se_pose_et_se_retire_corps_intact(tmp_path) -> None:
    cible = tmp_path / "t.md"
    cible.write_text("---\ntitle: Essai\nsensitivity: standard\n---\n\n## Transcript\n\n[00:00:01] Bonjour.\n",
                     encoding="utf-8")

    assert library.ecrire_champ_meta(cible, "report_error", "Le modèle ne répond pas.")
    assert "report_error: Le modèle ne répond pas." in cible.read_text(encoding="utf-8")
    assert not library.ecrire_champ_meta(cible, "report_error", "Le modèle ne répond pas.")

    assert library.ecrire_champ_meta(cible, "report_error", None)
    texte = cible.read_text(encoding="utf-8")
    assert "report_error" not in texte and "sensitivity: standard" in texte
    assert texte.endswith("## Transcript\n\n[00:00:01] Bonjour.\n")
    assert [p.name for p in tmp_path.iterdir()] == ["t.md"]


def test_un_cr_reussi_leve_la_reserve_du_transcript(monkeypatch, tmp_path, isolated_stores) -> None:
    source = tmp_path / "essai.md"
    source.write_text("---\ntitle: Essai\nreport_error: Le modèle ne répond pas.\n---\n\n"
                      + _rendu(diarise=False, horodatage=True), encoding="utf-8")
    item = {"meta": _meta(), "body": source.read_text(encoding="utf-8")}
    monkeypatch.setattr(app_report.library, "get_transcript", lambda name: item)
    monkeypatch.setattr(app_report.library, "transcript_path", lambda name: source)
    monkeypatch.setattr(app_report.library, "sync_file", lambda path: None)
    monkeypatch.setattr(app_report.semantic, "index_name", lambda name: 0)
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: reponse_structuree(k["schema"]))
    monkeypatch.setattr(report, "classify_genre", lambda *a, **k: "projet")

    resultat = report.generate_report(source.name, provider="mlx")

    assert (tmp_path / resultat["name"]).exists()
    assert "report_error" not in source.read_text(encoding="utf-8")
