"""Les formats de transcript acceptés ancrent les faits ECL, locuteur compris."""
from __future__ import annotations

import json

import pytest

from core import docid, ecl, library, projects

pytestmark = [pytest.mark.integration]

PROFIL = "# Essai\n\n## Profil\n\n**Thèmes :** Tarifs\n\n## Transcript\n\n"
PRIX = "après discussion on fixe le prix de vente à 25 euros"
GRILLE = "Bruno prépare la grille tarifaire pour jeudi"

# format → (lignes du transcript, horodatages attendus, locuteurs attendus des deux répliques)
FORMATS = {
    "court": ([f"[00:10] {PRIX}", f"[00:38] {GRILLE}"],
              ["00:00:10", "00:00:38"], [None, None]),
    "au-dela-de-l-heure": ([f"[75:10] {PRIX}", f"[75:38] {GRILLE}"],
                           ["01:15:10", "01:15:38"], [None, None]),
    "nom-avant": ([f"Alice [00:00:10] {PRIX}", f"Bruno Martin [00:00:38] {GRILLE}"],
                  ["00:00:10", "00:00:38"], ["Alice", "Bruno Martin"]),
    "nom-deux-points": ([f"[00:00:10] Alice : {PRIX}", f"[00:00:38] Bruno : {GRILLE}",
                         "[00:00:45] Alice : merci à tous", "[00:00:50] Bruno : à jeudi"],
                        ["00:00:10", "00:00:38"], ["Alice", "Bruno"]),
}


def _corps(format_: str) -> str:
    return PROFIL + "\n".join(FORMATS[format_][0]) + "\n"


# ---------- ECL ----------

PROPOSES = [
    {"type": "decision", "horodatage": "00:00:12", "citation": "on fixe le prix de vente à 25 euros",
     "enonce": "Le prix de vente est fixé à 25 euros."},
    {"type": "action", "horodatage": "00:00:40", "citation": GRILLE,
     "enonce": "Bruno prépare la grille tarifaire.", "porteur": "Bruno"},
]


class FauxModele:
    """Propose les deux faits, à l'horodatage de l'extrait décalé de deux secondes."""

    def __init__(self, decalage_s: int = 0):
        self.decalage_s, self.extraits = decalage_s, []

    def __call__(self, system, user, **options):
        self.extraits.append(user)
        faits = []
        for fait in PROPOSES:
            h, m, s = (int(p) for p in fait["horodatage"].split(":"))
            t = h * 3600 + m * 60 + s + self.decalage_s
            faits.append({**fait, "horodatage": f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}"})
        return {"faits": faits}


@pytest.fixture
def bibliotheque(isolated_stores, monkeypatch):
    from core import semantic
    from core.config import EMBED_DIM
    vecteur = [1.0] + [0.0] * (EMBED_DIM - 1)
    monkeypatch.setattr(semantic.embed, "embed_documents", lambda textes, **_k: [vecteur] * len(textes))
    monkeypatch.setattr(semantic.embed, "embed_query", lambda t, **_k: vecteur)
    sortie = isolated_stores["output_dir"]
    projet = projects.ensure_inbox(sortie)
    for format_ in FORMATS:
        (sortie / f"{format_}.md").write_text(
            f"---\nid: {docid.nouveau()}\nmeeting_id: {docid.nouveau()}\nproject_id: {projet.id}\n"
            f"title: {format_}\ndate: '2026-03-01'\nlanguage: fr\nsensitivity: standard\n---\n\n"
            + _corps(format_), encoding="utf-8")
    library.reindex()
    return sortie


@pytest.mark.parametrize("format_", sorted(FORMATS))
def test_l_ecl_ancre_ses_faits_sur_la_replique(monkeypatch, bibliotheque, format_) -> None:
    lignes, horodatages, locuteurs = FORMATS[format_]
    # Le modèle annonce chaque horodatage à deux secondes près.
    debut = sum(int(p) * f for p, f in zip(horodatages[0].split(":"), (3600, 60, 1)))
    faux = FauxModele(decalage_s=debut - 12 + 2)
    monkeypatch.setattr(ecl, "_modele", faux)

    bilan = ecl.extraire(f"{format_}.md")

    assert (bilan["gardes"], bilan["refuses"]) == (2, 0)
    assert len(faux.extraits) == 1
    # L'extrait donné au modèle porte la forme canonique, jamais celle du fichier.
    assert f"[{horodatages[0]}]" in faux.extraits[0]
    contenu = json.loads((bibliotheque / ".ecl" / f"{bilan['document_id']}.json").read_text(encoding="utf-8"))
    decision, action = sorted(contenu["faits"], key=lambda f: f["type"], reverse=True)
    assert (decision["type"], decision["horodatage"], decision["locuteur"]) == (
        "decision", horodatages[0], locuteurs[0])
    assert (action["type"], action["horodatage"], action["locuteur"], action["porteur"]) == (
        "action", horodatages[1], locuteurs[1], "Bruno")
    assert decision["secondes"] == debut
    assert decision["citation"] in lignes[0] and action["citation"] in lignes[1]
