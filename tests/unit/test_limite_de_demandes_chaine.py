"""Réponses aux quotas des faits, de la façade et du rapport historique."""
from __future__ import annotations

import importlib

import pytest

from core import llm
from tests.unit.test_llm_nomme import CLE, MODELE, Transport, environnement_propre  # noqa: F401 — fixture autouse réutilisée

pytestmark = pytest.mark.unit

PHRASE = "Quota atteint chez OpenRouter"


@pytest.fixture
def quota(monkeypatch):
    nomme = importlib.import_module("core.llm_nomme")
    monkeypatch.setenv(nomme.PROFILS["openrouter"].variable_cle, CLE)
    monkeypatch.setenv(f"MEMOGLYPH_{nomme.PROFILS['openrouter'].variable_modele}", MODELE)
    t = Transport()
    t.statut = 429
    monkeypatch.setattr(nomme, "client_sans_fuite", t.fabrique)
    return t


def test_une_tranche_du_map_reduce_perdue_sur_un_429_dit_la_phrase(quota) -> None:
    """Le chemin « historique » (`report.map_summarize_chunks`) garde le texte de l'exception dans la liste des perdues."""
    from core import report
    contexte, perdues = report.map_summarize_chunks(["premier extrait", "second extrait"], "fr",
                                                    provider="openrouter", envoi=None)
    assert contexte == "" or "Tranche" not in contexte
    assert len(perdues) == 2 and all(PHRASE in p for p in perdues)
    assert all(CLE not in p and "corps-brut-du-service" not in p for p in perdues)


def test_le_texte_de_l_echec_d_une_tranche_de_l_ecl_porte_la_phrase(quota) -> None:
    """L'ECL note `f"{type(exc).__name__}: {exc}"` dans son journal : le nom de classe ET la phrase y figurent."""
    with pytest.raises(llm.LLMError) as exc:
        llm.chat_json("s", "u", provider="openrouter", envoi=None)
    assert f"{type(exc.value).__name__}: {exc.value}".startswith(f"LimiteDeDemandes: {PHRASE}")


def test_constat_le_classifieur_de_genre_est_muet_sur_un_429(quota) -> None:
    """CONSTAT. `report.classify_genre` absorbe toute panne et rend le gabarit générique, sans rien dire (décision antérieure :
    « le CR doit rester possible sans classifieur »). Un quota atteint y est silencieux comme une panne quelconque."""
    from core import report, templates
    genre = report.classify_genre("[00:00:01] Bonjour tout le monde, on commence la réunion.", "fr",
                                  provider="openrouter", envoi=None)
    assert genre == templates.GENERIC


def test_la_facade_laisse_passer_le_type_de_la_limite(quota) -> None:
    nomme = importlib.import_module("core.llm_nomme")
    with pytest.raises(nomme.LimiteDeDemandes):
        llm.chat("s", "u", provider="openrouter", envoi=None)


def test_constat_le_tableau_des_codes_ne_connait_pas_l_extraction_en_panne_de_l_ecl() -> None:
    """CONSTAT de mécanisme seulement : `ExtractionEnPanne` n'est pas au tableau, elle se lit donc « erreur inattendue ».
    (Le comportement de bout en bout est dans `test_gratuits_api.py` ; l'Assistant aussi.)"""
    from core import ecl, erreurs
    assert erreurs.code_de(ecl.ExtractionEnPanne("rien"))[0] == "step.error.unexpected"
