"""Mistral et OVH dans la chaîne, le quota (429, sans nouvel essai), la clé absente et le contrôle avant envoi (A2.7, P2).
Les services sont simulés par httpx.MockTransport : aucun réseau, aucun appel réel, aucune clé réelle."""
import json

import httpx
import pytest

from core import compte_rendu as cr
from core.compte_rendu import erreurs, fournisseurs

CLE = "cle-de-test-0000"
ENV = {"MISTRAL_API_KEY": CLE, "OVH_AI_ENDPOINTS_ACCESS_TOKEN": CLE}


def _cr_valide(g) -> str:
    d = {"resume": "Réunion sur le budget."} if g.resume else {}
    d.update({r.id: [] for r in g.rubriques})
    d[g.rubriques[0].id] = [{c: ("00:00:01" if c == "horodatage" else "le budget de la plateforme")
                             for c in g.rubriques[0].champs}]
    return json.dumps(d, ensure_ascii=False)


def _ok(contenu: str, modele: str = "m") -> httpx.Response:
    return httpx.Response(200, json={"model": modele, "choices": [{"message": {"content": contenu},
                                                                   "finish_reason": "stop"}],
                                     "usage": {"prompt_tokens": 100, "completion_tokens": 50}})


def _quota(retry_after=None) -> httpx.Response:
    entetes = {"retry-after": str(retry_after)} if retry_after is not None else {}
    return httpx.Response(429, headers=entetes, json={"message": "Requests rate limit exceeded"})


class Service:
    """Rejoue une suite de réponses ; garde chaque requête reçue."""

    def __init__(self, reponses):
        self.reponses, self.requetes = list(reponses), []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requetes.append(request)
        return self.reponses.pop(0)


@pytest.fixture
def prep(transcription):
    return cr.preparer(transcription, "generique")


def _appeler(prep, service, modele, env=ENV, **kw):
    fournisseur, mid = fournisseurs.resoudre(modele)
    r = fournisseurs.reglages_effectifs(cr.Reglages(modele=modele, effort=kw.pop("effort", None)), None)
    with httpx.Client(transport=httpx.MockTransport(service)) as c:
        return fournisseurs.appeler(fournisseur, mid, prep.systeme, prep.transcript, prep.gabarit, r,
                                    client=c, env=env, dormir=lambda s: None, **kw)


# ── Résolution des noms ──

@pytest.mark.parametrize("modele, attendu", [
    ("mistral:ministral-14b-2512", ("mistral", "ministral-14b-2512")),
    ("ministral", ("mistral", "ministral-14b-2512")),
    ("ovh:Mistral-Small-3.2-24B-Instruct-2506", ("ovh", "Mistral-Small-3.2-24B-Instruct-2506")),
])
def test_resoudre_mistral_et_ovh(modele, attendu):
    assert fournisseurs.resoudre(modele) == attendu


@pytest.mark.parametrize("modele", ["mistral:", "ovh:", "ovh", "mistral"])
def test_un_nom_sans_identifiant_est_refuse(modele):
    with pytest.raises(cr.ModeleInconnu):
        fournisseurs.resoudre(modele)


def test_plafond_de_sortie_en_ligne():
    for modele in ("ministral", "ovh:x"):
        assert fournisseurs.reglages_effectifs(cr.Reglages(modele=modele), None).max_sortie == 16000


# ── Corps des requêtes ──

def test_mistral_corps_et_entetes(prep):
    s = Service([_ok(_cr_valide(prep.gabarit), "ministral-14b-2512")])
    texte, m = _appeler(prep, s, "ministral")
    req = s.requetes[0]
    assert str(req.url) == "https://api.mistral.ai/v1/chat/completions"
    assert req.headers["authorization"] == f"Bearer {CLE}"
    corps = json.loads(req.content)
    assert corps["model"] == "ministral-14b-2512"
    rf = corps["response_format"]
    assert rf["type"] == "json_schema" and rf["json_schema"]["strict"] is True
    assert rf["json_schema"]["name"] == "compte_rendu"
    assert rf["json_schema"]["schema"] == cr.schema_json(prep.gabarit)
    assert (corps["temperature"], corps["random_seed"], corps["max_tokens"]) == (0, 1, 16000)
    assert "seed" not in corps and "reasoning_effort" not in corps and "max_completion_tokens" not in corps
    assert [x["role"] for x in corps["messages"]] == ["system", "user"]
    assert json.loads(texte)
    assert m["jetons_lus"] == 100 and m["jetons_produits"] == 50
    assert m["cout_dollars"] == pytest.approx(150 * 0.20 / 1e6)


def test_ovh_corps_et_entetes(prep):
    s = Service([_ok(_cr_valide(prep.gabarit))])
    _, m = _appeler(prep, s, "ovh:Mistral-Small-3.2-24B-Instruct-2506")
    req = s.requetes[0]
    assert str(req.url) == "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1/chat/completions"
    assert req.headers["authorization"] == f"Bearer {CLE}"
    corps = json.loads(req.content)
    rf = corps["response_format"]
    assert rf["type"] == "json_schema" and "strict" not in rf["json_schema"]
    assert rf["json_schema"]["schema"] == cr.schema_json(prep.gabarit)
    assert (corps["temperature"], corps["max_tokens"]) == (0, 16000)
    assert m["cout_dollars"] is None          # aucun prix d'OVH inscrit : inconnu plutôt que deviné


def test_mistral_refuse_le_motif_puis_accepte_sans(prep):
    s = Service([httpx.Response(400, json={"message": "unsupported keyword: pattern"}),
                 _ok(_cr_valide(prep.gabarit))])
    _appeler(prep, s, "ministral")
    second = json.loads(s.requetes[1].content)["response_format"]["json_schema"]["schema"]
    assert second == cr.schema_json(prep.gabarit, motif=False)


def test_une_erreur_de_requete_en_ligne_n_est_pas_reessayee(prep):
    s = Service([httpx.Response(401, json={"message": "Unauthorized"})])
    with pytest.raises(cr.RequeteRefusee) as e:
        _appeler(prep, s, "ministral")
    assert not isinstance(e.value, cr.QuotaAtteint)
    assert len(s.requetes) == 1 and e.value.details["statut"] == 401


@pytest.mark.parametrize("modele", ["ministral", "ovh:x"])
def test_l_effort_ne_s_envoie_pas_a_mistral_ni_ovh(prep, modele):
    s = Service([])
    with pytest.raises(cr.EffortNonPermis):
        _appeler(prep, s, modele, effort="low")
    assert s.requetes == []


# ── Clé absente ──

@pytest.mark.parametrize("modele, variable", [("ministral", "MISTRAL_API_KEY"),
                                              ("ovh:x", "OVH_AI_ENDPOINTS_ACCESS_TOKEN")])
def test_cle_absente_aucune_requete(prep, modele, variable):
    s = Service([])
    vus = []
    with pytest.raises(cr.CleAbsente) as e:
        _appeler(prep, s, modele, env={}, avant_envoi=lambda f, sort: vus.append(f))
    assert e.value.details == {"variable": variable}
    assert s.requetes == [] and vus == []


def test_produire_lit_la_cle_dans_l_environnement(prep, monkeypatch):
    monkeypatch.setenv("MISTRAL_API_KEY", CLE)
    s = Service([_ok(_cr_valide(prep.gabarit))])
    with httpx.Client(transport=httpx.MockTransport(s)) as c:
        res = cr.produire(prep, cr.Reglages(modele="ministral"), client=c, dormir=lambda x: None)
    assert res.mesure["json_valide"] is True and len(s.requetes) == 1


# ── Contrôle avant envoi ──

@pytest.mark.parametrize("modele", ["ministral", "ovh:x", "haiku", "gpt"])
def test_le_controle_voit_un_envoi_sortant(prep, modele):
    env = {**ENV, "ANTHROPIC_API_KEY": CLE, "OPENAI_API_KEY": CLE}
    vus = []

    def refuser(fournisseur, sort):
        vus.append((fournisseur, sort))
        raise RuntimeError("envoi refusé par la règle de sensibilité")

    s = Service([])
    with pytest.raises(RuntimeError):
        _appeler(prep, s, modele, env=env, avant_envoi=refuser)
    assert vus == [(fournisseurs.resoudre(modele)[0], True)]
    assert s.requetes == []                  # le refus arrive avant toute connexion


def test_produire_transmet_le_controle(prep, monkeypatch):
    monkeypatch.setenv("OVH_AI_ENDPOINTS_ACCESS_TOKEN", CLE)
    vus = []
    s = Service([_ok(_cr_valide(prep.gabarit))])
    with httpx.Client(transport=httpx.MockTransport(s)) as c:
        cr.produire(prep, cr.Reglages(modele="ovh:x"), client=c, dormir=lambda x: None,
                    avant_envoi=lambda f, sort: vus.append((f, sort)))
    assert vus == [("ovh", True)]


@pytest.mark.parametrize("url, sort", [
    ("http://127.0.0.1:1235/v1", False), ("http://localhost:1235/v1", False), ("http://[::1]:9400/v1", False),
    ("http://127.0.0.2:9400/v1", False), ("http://10.0.0.5:1235/v1", True), ("https://exemple.org/v1", True),
    ("pas une adresse", True), ("http://[zz/v1", True),
])
def test_serveur_local_sortant_selon_son_adresse(url, sort):
    assert fournisseurs.sort_de_la_machine("local", cr.Reglages(url_local=url)) is sort


def test_ollama_selon_son_adresse():
    assert fournisseurs.sort_de_la_machine("ollama", cr.Reglages()) is False
    assert fournisseurs.sort_de_la_machine("ollama", cr.Reglages(url_ollama="http://192.168.1.4:11434")) is True


# ── Quota (429) ──

def test_quota_sans_traitement_ouvert_echoue_tout_de_suite(prep):
    s = Service([_quota(7)])
    with pytest.raises(cr.QuotaAtteint) as e:
        _appeler(prep, s, "ministral")
    assert len(s.requetes) == 1
    assert e.value.details == {"statut": 429, "essais": 1, "attente_annoncee_s": 7.0}
    assert "Mistral" in e.value.message and "autre modèle" in e.value.message
    assert isinstance(e.value, cr.RequeteRefusee) and e.value.code == "cr.fournisseur.quota"
    assert CLE not in str(e.value) and CLE not in json.dumps(e.value.details)


def test_quota_ne_reessaie_jamais_tout_seul(prep):
    s = Service([_quota(1), _ok(_cr_valide(prep.gabarit))])
    with pytest.raises(cr.QuotaAtteint):
        _appeler(prep, s, "ovh:x")
    assert len(s.requetes) == 1


@pytest.mark.parametrize("entete", ["Wed, 21 Oct 2026 07:28:00 GMT", "-3", "inf", "bientot"])
def test_quota_retry_after_illisible(prep, entete):
    s = Service([_quota(entete)])
    with pytest.raises(cr.QuotaAtteint) as e:
        _appeler(prep, s, "ministral")
    assert e.value.details["attente_annoncee_s"] is None


def test_quota_sans_retry_after(prep):
    s = Service([_quota()])
    with pytest.raises(cr.QuotaAtteint) as e:
        _appeler(prep, s, "ministral")
    assert e.value.details["attente_annoncee_s"] is None


def test_quota_existe_dans_la_liste_des_erreurs():
    assert erreurs.QuotaAtteint in erreurs.TOUTES
