"""Validation des sorties et du schéma des comptes rendus."""
import json

import pytest

from core import compte_rendu as cr


@pytest.fixture
def valide():
    g = cr.charger_gabarit("generique")
    contenu = {"resume": "Budget de la plateforme fictive."}
    for rubrique in g.rubriques:
        contenu[rubrique.id] = [{champ: "00:00:09" if champ == "horodatage" else "Budget de la plateforme"
                                 for champ in rubrique.champs}]
    return g, contenu


def test_champ_en_trop_refuse(valide):
    g, d = valide
    with pytest.raises(cr.SortieInvalide):
        cr.revalider(json.dumps({**d, "en_trop": []}), g)
    d["points_principaux"][0]["note"] = "x"
    with pytest.raises(cr.SortieInvalide):
        cr.revalider(json.dumps(d), g)


def test_heure_mal_formee_refusee(valide):
    g, d = valide
    d["points_principaux"][0]["horodatage"] = "1:23:45"
    with pytest.raises(cr.SortieInvalide) as e:
        cr.revalider(json.dumps(d), g)
    assert e.value.sortie == 2


def test_tronquee_ou_invalide_selon_la_fin(valide):
    g, d = valide
    coupe = json.dumps(d)[:-40]
    with pytest.raises(cr.SortieTronquee) as e:
        cr.revalider(coupe, g, fin="length")
    assert e.value.texte == coupe
    with pytest.raises(cr.SortieInvalide):
        cr.revalider(coupe, g, fin="stop")
    # Une réponse complète reste acceptée même si le plafond a été touché.
    assert cr.revalider(json.dumps(d), g, fin="length")


def test_schema_et_modele_ont_les_memes_champs():
    for nom in ("generique", "projet"):
        g = cr.charger_gabarit(nom)
        s = cr.schema_json(g)
        m = cr.modele_sortie(g)
        for r in g.rubriques:
            assert s["properties"][r.id]["items"]["required"] == list(r.champs)
            element = m.model_fields[r.id].annotation.__args__[0]
            assert list(element.model_fields) == list(r.champs)
        assert "pattern" not in json.dumps(cr.schema_json(g, motif=False))
