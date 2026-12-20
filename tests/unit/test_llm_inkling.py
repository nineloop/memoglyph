"""Moteur Inkling dans le processus (core/llm_inkling.py) : ses trois gestes, sans charger le modèle.

mlx-vlm, MLX et llguidance sont remplacés par des faux dans `sys.modules` : aucun poids n'est lu,
aucun runtime ML n'est importé. Le comportement réel de llguidance est couvert à part, dans
l'environnement qui a les paquets (voir la note d'intégration)."""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

from core import llm, llm_inkling
from core.llm_base import LLMMalformedOutputError
from core.llm_inkling import ENTETE_REPONSE, InklingEngine, InklingError, invite, tokenizer_pour_llguidance

transformers = pytest.importorskip("transformers")


class _Rapide(transformers.PreTrainedTokenizerFast):
    """Un tokenizer rapide sans vocabulaire : seul son type compte ici."""

    def __init__(self):  # noqa: D401 - pas d'appel au parent : aucun fichier à lire
        pass


class _Enveloppe:
    """Comme _Inkling2Tokenizer de mlx-vlm 0.8.2 et plus : le rapide est caché dans _tokenizer."""

    def __init__(self, dedans):
        object.__setattr__(self, "_tokenizer", dedans)

    def __getattr__(self, nom):
        return getattr(object.__getattribute__(self, "_tokenizer"), nom)


class _Processeur:
    def __init__(self, tok):
        self.tokenizer = tok


# ── Geste 1 : tokenizer déballé ──

def test_l_enveloppe_d_inkling_est_deballee_pour_llguidance():
    rapide = _Rapide()
    assert tokenizer_pour_llguidance(_Processeur(_Enveloppe(rapide))) is rapide


def test_un_tokenizer_deja_rapide_passe_tel_quel():
    rapide = _Rapide()
    assert tokenizer_pour_llguidance(_Processeur(rapide)) is rapide
    assert tokenizer_pour_llguidance(rapide) is rapide


def test_une_enveloppe_sans_rapide_dedans_n_est_pas_devinee():
    env = _Enveloppe(object())
    assert tokenizer_pour_llguidance(_Processeur(env)) is env


# ── Geste 2 : en-tête de réponse ──

def _appliquer(rendu="<invite>"):
    vu = {}

    def appliquer(processeur, config_modele, messages, **kw):
        vu.update(messages=messages, **kw)
        return rendu
    return appliquer, vu


def test_l_en_tete_termine_l_invite_quand_la_reflexion_est_coupee():
    appliquer, vu = _appliquer()
    texte = invite(None, {"model_type": "inkling2_loop"}, "Consigne", "Transcription", appliquer=appliquer)
    assert texte == "<invite>" + ENTETE_REPONSE
    assert [m["role"] for m in vu["messages"]] == ["system", "user"]
    assert vu["add_generation_prompt"] is True and vu["enable_thinking"] is False
    assert vu["reasoning_effort"] == "none"


@pytest.mark.parametrize("config_modele, effort", [({"model_type": "qwen3"}, "none"),
                                                   ({"model_type": "inkling2"}, "medium")])
def test_pas_d_en_tete_hors_inkling_ou_avec_reflexion(config_modele, effort):
    appliquer, _ = _appliquer()
    assert invite(None, config_modele, "c", "t", effort=effort, appliquer=appliquer) == "<invite>"


def test_l_en_tete_n_est_jamais_double():
    appliquer, _ = _appliquer("<invite>" + ENTETE_REPONSE)
    texte = invite(None, types.SimpleNamespace(model_type="inkling2"), "c", "t", appliquer=appliquer)
    assert texte.count(ENTETE_REPONSE) == 1


# ── Faux mlx-vlm : chargement, génération, déchargement ──

@pytest.fixture
def faux(monkeypatch):
    etat = {"charges": 0, "vides": 0, "graines": [], "constructions": [], "appels": []}
    rapide = _Rapide()
    processeur = _Processeur(_Enveloppe(rapide))
    modele = types.SimpleNamespace(config={"model_type": "inkling2_loop"})
    reponse = {"texte": json.dumps({"resume": "Une phrase."}), "fin": "stop"}

    def load(chemin):
        etat["charges"] += 1
        etat["chemin"] = chemin
        return modele, processeur

    def generate(m, p, texte, **kw):
        etat["appels"].append((texte, kw))
        return types.SimpleNamespace(text=reponse["texte"], finish_reason=reponse["fin"],
                                     prompt_tokens=120, generation_tokens=30)

    cache = {}

    def build(tok, schema):
        etat["constructions"].append(tok)
        cache[id(tok)] = "llg"
        return ("processeur", json.dumps(schema))

    mlx_vlm = types.ModuleType("mlx_vlm")
    mlx_vlm.load, mlx_vlm.generate = load, generate
    structured = types.ModuleType("mlx_vlm.structured")
    structured.build_json_schema_logits_processor = build
    structured._llg_tokenizer_cache = cache
    mlx_vlm.structured = structured
    prompt_utils = types.ModuleType("mlx_vlm.prompt_utils")
    prompt_utils.apply_chat_template = lambda p, c, messages, **kw: "<invite>"
    mlx = types.ModuleType("mlx")
    core = types.ModuleType("mlx.core")
    core.random = types.SimpleNamespace(seed=lambda s: etat["graines"].append(s))
    core.reset_peak_memory = lambda: None
    core.get_peak_memory = lambda: 21_000_000_000
    core.get_active_memory = lambda: 17_500_000_000
    core.get_cache_memory = lambda: 2_000_000_000
    core.clear_cache = lambda: etat.__setitem__("vides", etat["vides"] + 1)
    mlx.core = core
    monkeypatch.setattr(InklingEngine, "_dossier", lambda self: Path("/modeles") / self.model)
    for nom, mod in {"mlx_vlm": mlx_vlm, "mlx_vlm.structured": structured, "mlx_vlm.prompt_utils": prompt_utils,
                     "mlx": mlx, "mlx.core": core}.items():
        monkeypatch.setitem(sys.modules, nom, mod)
    etat.update(rapide=rapide, cache=cache, reponse=reponse)
    return etat


SCHEMA = {"type": "object", "properties": {"resume": {"type": "string"}}, "required": ["resume"]}


def test_rien_n_est_charge_a_la_construction(faux):
    moteur = InklingEngine("mon/inkling")
    assert not moteur.charge() and faux["charges"] == 0


def test_un_compte_rendu_charge_une_fois_impose_le_schema_et_coupe_la_reflexion(faux):
    moteur = InklingEngine("mon/inkling")
    d = moteur.chat_json("Consigne", "Transcription", schema=SCHEMA, max_tokens=8000, temperature=0, seed=1)
    moteur.chat_json("Consigne", "Transcription", schema=SCHEMA, temperature=0, seed=1)
    assert d == {"resume": "Une phrase."}
    assert faux["charges"] == 1 and faux["chemin"] == str(Path("/modeles/mon/inkling"))
    assert faux["constructions"] == [faux["rapide"], faux["rapide"]], "llguidance reçoit le tokenizer déballé"
    texte, kw = faux["appels"][0]
    assert texte.endswith(ENTETE_REPONSE)
    assert kw["logits_processors"] == [("processeur", json.dumps(SCHEMA))]
    assert kw["max_tokens"] == 8000 and kw["temperature"] == 0 and kw["enable_thinking"] is False
    assert kw["prefill_step_size"] == 2048, "le pas de préremplissage vient de la configuration"
    assert faux["graines"] == [1, 1]
    m = moteur.derniere_mesure
    assert (m["jetons_lus"], m["jetons_produits"], m["fin"]) == (120, 30, "stop")
    assert (m["pic_mlx_go"], m["active_mlx_go"], m["cache_mlx_go"]) == (21.0, 17.5, 2.0) and "chargement_s" in m


def test_le_dechargement_rend_poids_cache_et_tokenizer_puis_recharge(faux):
    moteur = InklingEngine("mon/inkling")
    moteur.chat_json("c", "t", schema=SCHEMA, temperature=0)
    assert id(faux["rapide"]) in faux["cache"]
    assert moteur.unload() is True
    assert not moteur.charge() and faux["vides"] == 1
    assert id(faux["rapide"]) not in faux["cache"], "le tokenizer de llguidance ne reste pas en cache"
    assert moteur.unload() is False, "rien à rendre la seconde fois"
    moteur.chat_json("c", "t", schema=SCHEMA, temperature=0)
    assert faux["charges"] == 2


def test_une_sortie_coupee_au_plafond_porte_son_motif(faux):
    faux["reponse"].update(texte='{"resume": "Une phr', fin="length")
    with pytest.raises(LLMMalformedOutputError) as e:
        InklingEngine("mon/inkling").chat_json("c", "t", schema=SCHEMA, temperature=0)
    assert e.value.finish_reason == "length" and e.value.brut == '{"resume": "Une phr'


def test_un_autre_modele_est_refuse_sans_charger(faux):
    with pytest.raises(InklingError):
        InklingEngine("mon/inkling").chat_json("c", "t", model="autre/modele", schema=SCHEMA)
    assert faux["charges"] == 0


def test_un_modele_absent_du_disque_n_est_jamais_telecharge(faux, monkeypatch):
    monkeypatch.setattr(InklingEngine, "_dossier", lambda self: None)
    with pytest.raises(InklingError, match="aucun téléchargement"):
        InklingEngine("mon/inkling").chat_json("c", "t", schema=SCHEMA)
    assert faux["charges"] == 0


# ── La façade ──

def test_inkling_est_local_et_absent_de_l_interface():
    assert llm.est_local("inkling") is True
    assert "inkling" in llm.HORS_INTERFACE and not llm.propose("inkling")
    assert isinstance(llm.moteur("inkling"), InklingEngine)


def test_le_compte_rendu_local_passe_par_inkling(monkeypatch):
    assert llm.moteur_compte_rendu("mlx") == "inkling"
    for autre in ("mistral", "openai", "anthropic", "ovh"):
        assert llm.moteur_compte_rendu(autre) == autre
    monkeypatch.setattr(llm, "est_local", lambda p="mlx": False)
    assert llm.moteur_compte_rendu("mlx") == "mlx", "un serveur MLX distant garde son serveur"


def test_importer_la_facade_n_importe_aucun_runtime_ml():
    assert llm_inkling.InklingEngine.__init__.__code__.co_names.count("load") == 0
    assert "mlx_vlm" not in llm_inkling.__dict__
