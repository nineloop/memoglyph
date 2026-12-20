"""Tests 1, 2 et 5 du contrat (section 10) : les gabarits se chargent, les mauvais sont refusés,
seuls les genres à engagements interrogent décisions et engagements."""
import re

import pytest
import yaml
from tests.compte_rendu.donnees import GENRES_A_ENGAGEMENTS

from core import compte_rendu as cr

DOSSIER = cr.contrat.DOSSIER_GABARITS
TOUS = sorted(p.stem for p in DOSSIER.glob("*.yaml"))


# ── Test 1 : chaque gabarit du dossier se charge et donne schéma, modèle de sortie et consigne ──

@pytest.mark.parametrize("nom", TOUS)
def test_chaque_gabarit_se_charge(nom):
    g = cr.charger_gabarit(nom)
    assert g.id == nom, "l'id doit être le nom du fichier"
    s = cr.schema_json(g)
    assert s["required"] == (["resume"] if g.resume else []) + [r.id for r in g.rubriques]
    assert list(cr.modele_sortie(g).model_fields) == s["required"]
    c = cr.consigne(g)
    assert "{questions}" not in c
    if any(r.question for r in g.rubriques):
        for i, r in enumerate(g.rubriques, 1):
            assert f"{i}. [{r.id}]" in c


def test_projets_se_chargent(projet_yaml):
    projet = cr.charger_projet(projet_yaml)
    assert cr.charger_gabarit(projet.gabarit).id == "projet"


# ── Test 2 : gabarits refusés ──

BASE = {"id": "essai", "version": 1, "langue": "fr", "genre": "generique",
        "consigne": "Tu rédiges un compte rendu en JSON selon le schéma, à partir de la transcription horodatée.",
        "rubriques": [{"id": "points", "titre": "Points", "champs": ["texte", "horodatage"]}]}


def _ecrire(tmp_path, **modifs):
    d = {**BASE, **modifs}
    p = tmp_path / "essai.yaml"
    p.write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
    return p


@pytest.mark.parametrize("modifs, motif", [
    ({"rubriques": BASE["rubriques"] * 2}, "même id"),
    ({"rubriques": [{"id": "resume", "titre": "R", "champs": ["texte"]}]}, "réservé"),
    ({"consigne": BASE["consigne"] + " {questions}"}, "chaque rubrique doit porter sa question"),
    ({"rubriques": [{**BASE["rubriques"][0], "question": "Quoi ?"}]}, "ne cite pas {questions}"),
    ({"inconnu": 1}, "Extra inputs"),
    ({"rubriques": [{"id": "r", "titre": "R", "champs": ["qui", "horodatage"]}]}, "texte ou quoi"),
    ({"consigne": "trop court"}, "at least 50"),
])
def test_gabarits_refuses(tmp_path, modifs, motif):
    with pytest.raises(cr.GabaritInvalide) as e:
        cr.charger_gabarit(_ecrire(tmp_path, **modifs))
    assert motif in e.value.message
    assert e.value.code == "cr.gabarit.invalide" and e.value.sortie == 1


def test_gabarit_introuvable():
    with pytest.raises(cr.FichierIntrouvable):
        cr.charger_gabarit("gabarit-qui-n-existe-pas")


# ── Test 5 : règle des décisions et engagements, lue dans les YAML (ancienne règle de core/templates.py) ──

MOTS_ENGAGEMENT = re.compile(r"d[ée]cision|engag|arbitrage|action", re.I)


@pytest.mark.parametrize("nom", TOUS)
def test_seuls_les_genres_a_engagements_interrogent_decisions(nom):
    g = cr.charger_gabarit(nom)
    touche = [r.id for r in g.rubriques
              if r.id in ("decisions", "engagements", "actions") or MOTS_ENGAGEMENT.search(r.question or "")]
    if g.genre in GENRES_A_ENGAGEMENTS:
        assert {"decisions", "engagements"} <= {r.id for r in g.rubriques}
    else:
        assert not touche, f"le genre {g.genre} ne doit interroger ni décisions ni engagements : {touche}"
