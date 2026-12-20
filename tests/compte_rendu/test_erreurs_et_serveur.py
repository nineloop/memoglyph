"""En plus des cinq tests du contrat : chaque exception typée, et la vie du serveur local (point 11.4).
Le serveur est simulé par httpx.MockTransport : aucun réseau, aucun modèle."""
import json

import httpx
import pytest

from core import compte_rendu as cr
from core.compte_rendu import erreurs, fournisseurs

URL = "http://127.0.0.1:9400/v1"


def _cr_valide(g) -> str:
    d = {"resume": "Réunion sur le budget."} if g.resume else {}
    d.update({r.id: [] for r in g.rubriques})
    d[g.rubriques[0].id] = [{c: ("00:00:01" if c == "horodatage" else "le budget de la plateforme")
                             for c in g.rubriques[0].champs}]
    return json.dumps(d, ensure_ascii=False)


def _reponse(contenu: str, fin: str = "stop") -> httpx.Response:
    return httpx.Response(200, json={"model": "q27", "choices": [{"message": {"content": contenu}, "finish_reason": fin}],
                                     "usage": {"prompt_tokens": 100, "completion_tokens": 50}})


class Serveur:
    """Rejoue une suite de réactions aux POST ; GET /models répond selon `modeles` (None : connexion refusée)."""

    def __init__(self, reactions, modeles=("q27",)):
        self.reactions, self.modeles, self.posts, self.gets, self.corps = list(reactions), modeles, 0, 0, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            self.gets += 1
            if self.modeles is None:
                raise httpx.ConnectError("refusé", request=request)
            return httpx.Response(200, json={"data": [{"id": m} for m in self.modeles]})
        self.posts += 1
        self.corps.append(json.loads(request.content))
        r = self.reactions.pop(0)
        if isinstance(r, type) and issubclass(r, Exception):
            raise r("simulé", request=request)
        return r


@pytest.fixture
def prep(transcription):
    return cr.preparer(transcription, "generique")


def _produire(prep, serveur, pauses=None, **reglages):
    r = cr.Reglages(modele="local:q27", url_local=URL, **reglages)
    with httpx.Client(transport=httpx.MockTransport(serveur)) as c:
        return cr.produire(prep, r, client=c, dormir=(pauses.append if pauses is not None else lambda s: None))


# ── Vie du serveur local ──

def test_coupure_puis_un_seul_nouvel_essai(prep):
    s, pauses = Serveur([httpx.ReadError, _reponse(_cr_valide(prep.gabarit))]), []
    res = _produire(prep, s, pauses)
    assert (s.posts, s.gets, pauses) == (2, 1, [30])
    assert res.mesure["essais"] == 2 and res.mesure["json_valide"]


def test_moteur_tue_modele_decharge(prep):
    s = Serveur([httpx.RemoteProtocolError], modeles=())
    with pytest.raises(cr.ModeleNonCharge) as e:
        _produire(prep, s)
    assert s.posts == 1 and "lms load" in e.value.message


def test_serveur_injoignable(prep):
    s = Serveur([httpx.ConnectError], modeles=None)
    with pytest.raises(cr.ServeurInjoignable):
        _produire(prep, s)
    assert s.posts == 1


def test_deux_coupures_et_c_est_fini(prep):
    s = Serveur([httpx.ReadError, httpx.ReadError])
    with pytest.raises(cr.MoteurInterrompu) as e:
        _produire(prep, s)
    assert s.posts == 2 and e.value.details["essais"] == 2


def test_erreur_400_tardive_traitee_comme_coupure(prep):
    # L'incident du 05/12 à 14:01 : moteur tué, erreur 400 après environ 6 minutes d'appel.
    s = Serveur([httpx.Response(400, json={"error": "Model has unloaded"}), _reponse(_cr_valide(prep.gabarit))])
    _produire(prep, s, seuil_coupure_s=-1)
    assert s.posts == 2


def test_erreur_400_immediate_sans_nouvel_essai(prep):
    echo = "Authorization: Bearer essai-secret. Transcription répétée."
    s = Serveur([httpx.Response(400, json={"error": echo})])
    with pytest.raises(cr.RequeteRefusee) as e:
        _produire(prep, s)
    assert (s.posts, s.gets) == (1, 0) and e.value.details["statut"] == 400
    assert str(e.value) == "le fournisseur a répondu avec le statut HTTP 400"
    assert e.value.details == {"statut": 400, "essais": 1}


def test_sortie_tronquee_jamais_reessayee(prep):
    s = Serveur([_reponse(_cr_valide(prep.gabarit)[:-20], fin="length")])
    with pytest.raises(cr.SortieTronquee) as e:
        _produire(prep, s)
    assert s.posts == 1
    assert e.value.mesure["json_valide"] is False and e.value.texte


def test_echec_persiste_le_diagnostic_sans_reponse_ni_secret(tmp_path, prep):
    echo = "Authorization: Bearer essai-secret. Transcription répétée."
    serveur = Serveur([_reponse(json.dumps({"resume": echo, "champ_invalide": echo}))])
    with pytest.raises(cr.SortieInvalide) as e:
        _produire(prep, serveur)
    cr.ecrire_echec(e.value, tmp_path)
    assert e.value.__cause__ is None
    assert echo not in str(e.value) and echo not in str(e.value.details)
    assert json.loads((tmp_path / "cr.json").read_text()) == {"code": e.value.code}
    assert json.loads((tmp_path / "mesure.json").read_text()) == {
        "code": e.value.code, "json_valide": False, "jetons_lus": 100, "jetons_produits": 50,
        "temps_s": e.value.mesure["temps_s"], "lignes_transcript": 3,
    }


def test_delai_depasse_sans_nouvel_essai(prep):
    s = Serveur([httpx.ReadTimeout])
    with pytest.raises(cr.DelaiDepasse):
        _produire(prep, s)
    assert s.posts == 1


def test_repli_sans_motif(prep):
    s = Serveur([httpx.Response(400, text="unsupported keyword: pattern"), _reponse(_cr_valide(prep.gabarit))])
    _produire(prep, s)
    assert s.posts == 2
    assert "pattern" in json.dumps(s.corps[0]) and "pattern" not in json.dumps(s.corps[1])


def test_corps_envoye_au_serveur_local(prep):
    s = Serveur([_reponse(_cr_valide(prep.gabarit))])
    _produire(prep, s, max_sortie=6000)
    c = s.corps[0]
    assert (c["temperature"], c["seed"], c["max_tokens"], c["stream"]) == (0, 1, 6000, False)
    assert "reasoning_effort" not in c                       # réflexion active : rien n'est envoyé
    assert c["response_format"]["json_schema"]["schema"] == cr.schema_json(prep.gabarit)


def test_anthropic_pas_de_second_appel_sur_400_pattern(prep):
    # Le motif est déjà absent du schéma envoyé à Anthropic : un 400 « pattern » ne doit pas être renvoyé.
    s = Serveur([httpx.Response(400, text="pattern not supported")])
    r = fournisseurs.reglages_effectifs(cr.Reglages(modele="haiku"), None)
    with httpx.Client(transport=httpx.MockTransport(s)) as c, pytest.raises(cr.RequeteRefusee):
        fournisseurs.appeler("anthropic", "claude-haiku-5-5", prep.systeme, prep.transcript, prep.gabarit, r,
                             client=c, env={"ANTHROPIC_API_KEY": "essai"})
    assert s.posts == 1


def test_ollama_adresse_reglable_et_reflexion_mesuree(prep):
    adresse = "http://127.0.0.1:9201"

    def serveur(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == f"{adresse}/api/chat"
        corps = json.loads(request.content)
        assert corps["think"] is False and corps["format"]["type"] == "object"
        return httpx.Response(200, json={
            "message": {"content": _cr_valide(prep.gabarit), "thinking": "texte"},
            "prompt_eval_count": 120, "eval_count": 40, "done_reason": "stop",
        })

    reglages = cr.Reglages(modele="ollama:essai", max_sortie=500, url_ollama=f"{adresse}/")
    with httpx.Client(transport=httpx.MockTransport(serveur)) as client:
        texte, mesure = fournisseurs.appeler("ollama", "essai", prep.systeme, prep.transcript, prep.gabarit,
                                             reglages, client=client)
    assert texte == _cr_valide(prep.gabarit)
    assert mesure["reflexion_caracteres"] == 5 and mesure["fin"] == "stop"


# ── Exceptions levées avant tout appel ──

def test_effort_none_hors_local(prep):
    with pytest.raises(cr.EffortNonPermis):
        cr.produire(prep, cr.Reglages(modele="haiku", effort="none"))


def test_modele_inconnu(prep):
    with pytest.raises(cr.ModeleInconnu):
        cr.produire(prep, cr.Reglages(modele="groq:large"))


def test_cle_absente(prep):
    with pytest.raises(cr.CleAbsente) as e:
        fournisseurs.appeler("anthropic", "claude-haiku-5-5", prep.systeme, prep.transcript, prep.gabarit,
                             fournisseurs.reglages_effectifs(cr.Reglages(modele="haiku"), None), env={})
    assert e.value.details == {"variable": "ANTHROPIC_API_KEY"}


def test_transcription_sans_horodatage(tmp_path):
    p = tmp_path / "vide.md"
    p.write_text("Bonjour à tous.\nPas d'heure ici.\n", encoding="utf-8")
    with pytest.raises(cr.TranscriptNonCitable):
        cr.preparer(p, "projet")


def test_projet_type(projet_yaml, tmp_path):
    projet = cr.charger_projet(projet_yaml)
    r = fournisseurs.reglages_effectifs(None, projet)
    assert (r.modele, r.max_sortie, r.effort) == ("local:q27", 8000, None)
    assert fournisseurs.reglages_effectifs(cr.Reglages(modele="haiku"), None).max_sortie == 16000
    assert fournisseurs.reglages_effectifs(None, None).max_sortie == 8000
    p = tmp_path / "p.yaml"
    p.write_text("id: p\ngabarit: projet\nmodeles: {plafond: 3}\n", encoding="utf-8")
    with pytest.raises(cr.ProjetInvalide):
        cr.charger_projet(p)


def test_chaque_erreur_a_un_code_unique():
    codes = [e.code for e in erreurs.TOUTES]
    assert len(set(codes)) == len(codes)
    assert {e.sortie for e in erreurs.TOUTES} == {1, 2}
    assert all(issubclass(e, cr.ErreurChaine) for e in erreurs.TOUTES)
