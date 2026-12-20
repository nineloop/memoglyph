"""Le H1 d'un compte rendu porte le titre lisible de la réunion, pas le slug.

Les deux générateurs écrivaient « # Compte-rendu — <slug> » : le titre lu dans le
front-matter du transcript est `slugify(source.stem)`. Ils passent maintenant par
`library.titre_lisible` (titre saisi, sinon nom de la source). Aucun appel modèle :
les étapes sont simulées.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from core import docid, library, llm, projects
from tests.compte_rendu.donnees import reponse_structuree

pytestmark = pytest.mark.unit

SOURCE = "AMI IS1009a, réunion de lancement d'une télécommande.wav"
SLUG = "ami-is1009a-réunion-de-lancement-dune-télécommande"
LISIBLE = "AMI IS1009a, réunion de lancement d'une télécommande"
CORPS = ("## Transcript\n\n**Speaker 1** [00:00:01] On fixe le prix de vente.\n"
         "**Speaker 2** [00:00:05] D'accord pour vingt-cinq euros.\n")


def _h1(contenu: str) -> str:
    _meta, corps = library._split_frontmatter(contenu)
    return next(ligne for ligne in corps.splitlines() if ligne.startswith("# "))


@pytest.fixture
def transcript_importe(isolated_stores, monkeypatch) -> str:
    from core import semantic

    monkeypatch.setattr(semantic, "index_name", lambda *a, **k: None)
    sortie = Path(isolated_stores["output_dir"])
    projects.ensure_inbox(sortie)
    nom = f"{SLUG}.md"
    (sortie / nom).write_text(
        f"---\nid: {docid.nouveau()}\nmeeting_id: {docid.nouveau()}\n"
        f"project_id: {projects.load(sortie).id}\ntitle: {SLUG}\nsource: \"{SOURCE}\"\n"
        f"language: fr\n---\n\n{CORPS}", encoding="utf-8")
    library.reindex()
    return nom


def test_le_cr_herite_ecrit_le_titre_lisible_dans_son_h1(monkeypatch, transcript_importe) -> None:
    from core import report

    monkeypatch.setattr(report.llm, "is_available", lambda **k: True)
    monkeypatch.setattr(report.llm, "chat_json", lambda *a, **k: {"sections": []})
    monkeypatch.setattr(report.llm, "chat", lambda *a, **k: "generique")
    monkeypatch.setattr(report.report_citations, "render_structured",
                        lambda *a, **k: "## Décisions\n\n- Prix fixé [source 00:00:05]\n")

    resultat = report.make_report(transcript_importe)

    assert _h1(resultat["content"]) == f"# Compte rendu — {LISIBLE}"
    meta, _ = library._split_frontmatter(resultat["content"])
    assert meta["title"] == f"{LISIBLE} — compte rendu"


def test_le_cr_de_l_application_ecrit_le_titre_lisible_dans_son_h1(monkeypatch, transcript_importe) -> None:
    from core import report

    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: reponse_structuree(k["schema"]))
    monkeypatch.setattr(report, "classify_genre", lambda *a, **k: "generique")

    resultat = report.generate_report(transcript_importe, provider="mlx")

    assert _h1(resultat["content"]) == f"# Compte rendu — {LISIBLE}"
    front, _ = library._split_frontmatter(resultat["content"])
    assert front["title"] == f"{LISIBLE} — compte rendu"
