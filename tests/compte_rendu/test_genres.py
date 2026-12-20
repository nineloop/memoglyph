"""Les gabarits YAML conservent les questions et produisent un schéma valide.
Une sortie minimale est revalidée sans appeler de modèle, à partir de la fixture de référence."""
import json
from pathlib import Path

import pytest
from tests.compte_rendu.donnees import GENRES_A_ENGAGEMENTS

from core import compte_rendu as cr

REF = json.loads((Path(__file__).parent / "fixtures/templates-15c8760.json").read_text(encoding="utf-8"))
GENRES = REF["genres"]
# La question sur les engagements précise comment indiquer le responsable.
ECARTS_VOULUS = {("projet", "engagements")}


def test_un_gabarit_par_genre():
    presents = {p.stem for p in cr.contrat.DOSSIER_GABARITS.glob("*.yaml")}
    assert set(GENRES) <= presents, f"genres sans gabarit : {sorted(set(GENRES) - presents)}"
    assert set(REF["commitment_genres"]) == GENRES_A_ENGAGEMENTS


# Rang des questions d'interprétation retirées par rapport à templates.py.
RETIREES_Q15 = {"keynote": {0, 3}}   # these, moments_marquants


@pytest.mark.parametrize("genre", GENRES)
def test_questions_reprises_mot_pour_mot(genre):
    g = cr.charger_gabarit(genre)
    assert (g.id, g.genre, g.langue) == (genre, genre, "fr")
    attendues = [q for i, q in enumerate(REF["questions"][genre]["fr"]) if i not in RETIREES_Q15.get(genre, set())]
    assert len(g.rubriques) == len(attendues), "une rubrique par question gardée, ni plus ni moins"
    for r, q in zip(g.rubriques, attendues):
        if (genre, r.id) not in ECARTS_VOULUS:
            assert r.question == q, f"{genre}.{r.id} : question changée"


def _sortie(g, vide: bool) -> str:
    d = {"resume": "Une phrase de résumé."} if g.resume else {}
    for r in g.rubriques:
        el = {c: ("00:00:01" if c == "horodatage" else "le budget de la plateforme") for c in r.champs}
        d[r.id] = [] if vide else [el]
    return json.dumps(d, ensure_ascii=False)


@pytest.mark.parametrize("genre", ["projet", "steerco"])
def test_le_titre_actions_garde_l_identifiant_engagements(genre):
    gabarit = cr.charger_gabarit(genre)
    rapport = json.loads(_sortie(gabarit, vide=True))
    contenu = cr.en_markdown(rapport, gabarit, {}, [], "modèle de test")
    assert "\n## Actions\n\n_Aucun._" in contenu
    assert "engagements" in cr.schema_json(gabarit)["properties"]


@pytest.mark.parametrize("genre", GENRES)
@pytest.mark.parametrize("vide", [False, True], ids=["un-element", "tout-aucun"])
def test_sortie_minimale_revalidee(genre, vide):
    g = cr.charger_gabarit(genre)
    schema = cr.schema_json(g)
    assert set(schema["properties"]) == {"resume"} | {r.id for r in g.rubriques}
    d = cr.revalider(_sortie(g, vide), g)
    assert all(d[r.id] == ([] if vide else d[r.id]) for r in g.rubriques)


@pytest.mark.parametrize("genre", GENRES)
def test_sortie_hors_contrat_refusee(genre):
    g = cr.charger_gabarit(genre)
    d = json.loads(_sortie(g, False))
    d[g.rubriques[0].id][0]["horodatage"] = "1:2"
    with pytest.raises(cr.SortieInvalide):
        cr.revalider(json.dumps(d), g)


def test_webinaire_question_et_reponse_separees():
    """`questions_public` du webinaire a un champ `reponse` à côté de la question.
    La réponse est exigée par le schéma (chaîne vide s'il n'y en a pas), rendue après la question, gardée dans l'index ;
    la vérification des citations ne lit que la question, dite à l'heure citée."""
    g = cr.charger_gabarit("webinar")
    assert g.version == 3
    r = next(x for x in g.rubriques if x.id == "questions_public")
    assert r.champs == ["texte", "reponse", "horodatage"]
    el = cr.schema_json(g)["properties"]["questions_public"]["items"]
    assert set(el["required"]) == {"texte", "reponse", "horodatage"}
    d = json.loads(_sortie(g, False))
    d["questions_public"] = [{"texte": "Peut-on financer par l'entreprise ?", "reponse": "Oui, avec les attestations.",
                              "horodatage": "00:00:01"},
                             {"texte": "Y a-t-il une autre session ?", "reponse": "", "horodatage": "00:00:09"}]
    sortie = cr.revalider(json.dumps(d, ensure_ascii=False), g)
    sans = json.loads(json.dumps(d))
    del sans["questions_public"][0]["reponse"]
    with pytest.raises(cr.SortieInvalide):
        cr.revalider(json.dumps(sans), g)
    md = cr.rendu.en_markdown(sortie, g, {"title": "Essai", "date": "2026-12-05"}, [], "essai")
    assert "Peut-on financer par l'entreprise ? — _Réponse_ : Oui, avec les attestations." in md
    assert "_Réponse_ :  " not in md and md.count("_Réponse_") == 1
    index = cr.rendu.en_index(sortie, g, {"id": "essai"}, [], "essai")
    q = [x for x in index if x["rubrique"] == "questions_public"]
    assert [x["reponse"] for x in q] == ["Oui, avec les attestations.", ""]
    assert all("reponse" not in x for x in index if x["rubrique"] != "questions_public")
    lignes = [(1, "00:00:01", "Est-ce qu'on peut financer par l'entreprise ?"), (40, "00:00:40", "Oui, avec les attestations.")]
    v = cr.citations.verifier_citations({"questions_public": sortie["questions_public"][:1]}, g, lignes)
    assert v[0]["verdict"] in ("juste", "non concluante") and "attestations" not in cr.citations.mots(v[0]["texte"])


def test_transcription_avec_locuteurs_lue_a_part():
    """A4.6 : lignes `**Speaker N** [hh:mm:ss] texte` de l'application ; le locuteur reste hors du texte cité."""
    from core.compte_rendu.transcription import analyser_transcription, texte_pour_modele
    t = ("---\nlangue: fr\n---\n\n# Titre\n\n## Transcript\n\n"
         "**Speaker 1** [00:00:05] Bonjour à tous.\n\n"
         "**Speaker 2** [00:00:09] Je vais envoyer le devis.\n\n"
         "**Speaker ?** [00:01:02] Oui.\n\n"
         "**Speaker 1** sans heure, ignorée\n")
    meta, lignes = analyser_transcription(t)
    assert meta == {"langue": "fr"}
    assert lignes == [(5, "00:00:05", "Bonjour à tous."), (9, "00:00:09", "Je vais envoyer le devis."),
                      (62, "00:01:02", "Oui.")]
    assert [ligne.locuteur for ligne in lignes] == ["Speaker 1", "Speaker 2", "Speaker ?"]
    assert texte_pour_modele(lignes) == ("[00:00:05] S1 : Bonjour à tous.\n"
                                         "[00:00:09] S2 : Je vais envoyer le devis.\n"
                                         "[00:01:02] S? : Oui.")


def test_transcription_sans_locuteurs_inchangee():
    """Sans locuteurs, le texte envoyé au modèle est celui d'avant A4.6, octet pour octet."""
    from core.compte_rendu.transcription import analyser_transcription, texte_pour_modele
    t = "[00:00:05] Bonjour à tous.\n\n[00:00:09]Je vais envoyer le devis.\n"
    _, lignes = analyser_transcription(t)
    assert all(ligne.locuteur is None for ligne in lignes)
    assert texte_pour_modele(lignes) == "\n".join(f"[{h}] {x}" for _, h, x in lignes)
    assert texte_pour_modele(lignes) == "[00:00:05] Bonjour à tous.\n[00:00:09] Je vais envoyer le devis."


def test_etiquette_courte_garde_un_nom():
    from core.compte_rendu.transcription import etiquette_courte
    assert etiquette_courte("Speaker 12") == "S12"
    assert etiquette_courte("Speaker ?") == "S?"
    assert etiquette_courte("Awa") == "Awa"


def test_q15_rubriques_d_interpretation_retirees_et_citations_partout():
    """Chaque rubrique porte un horodatage. Le keynote contient les rubriques factuelles."""
    k = cr.charger_gabarit("keynote")
    assert k.version == 3 and [r.id for r in k.rubriques] == ["arguments", "annonces", "public"]
    for f in sorted(cr.contrat.DOSSIER_GABARITS.glob("*.yaml")):
        g = cr.charger_gabarit(f.stem)
        assert all("horodatage" in r.champs for r in g.rubriques), f.stem
