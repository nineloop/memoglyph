"""Le chemin produit utilise le fournisseur choisi et le contrat du compte rendu."""

import json

import httpx
import pytest

from core import compte_rendu as cr, config, erreurs, library, llm, report, sensitivity
from core.experimental import app_report
from core.points_reprise import PointsReprise
from tests.compte_rendu.test_application import source as source


_MODELES = {
    "anthropic": ("ANTHROPIC_API_KEY", "ANTHROPIC_CHAT_MODEL", "claude-exemple", "api.anthropic.com"),
    "openai": ("OPENAI_API_KEY", "OPENAI_CHAT_MODEL", "modele-openai-explicite", "api.openai.com"),
    "mistral": ("MISTRAL_API_KEY", "MISTRAL_CHAT_MODEL", "modele-mistral-explicite", "api.mistral.ai"),
    "ovh": ("OVH_AI_ENDPOINTS_ACCESS_TOKEN", "OVH_CHAT_MODEL", "modele-ovh-explicite",
            "oai.endpoints.kepler.ai.cloud.ovh.net"),
}
_CLE = "cle-factice-pour-les-tests"


@pytest.fixture
def simulation(source, monkeypatch):
    chemin, meta = source
    meta["sensitivity"] = "standard"
    monkeypatch.setattr(library, "envoi_du_document", lambda *_: sensitivity.Envoi("standard", None))
    for fournisseur, (cle, variable_modele, modele, _) in _MODELES.items():
        monkeypatch.setattr(config, cle, _CLE)
        module = config if fournisseur == "ovh" else getattr(llm, f"llm_{fournisseur}")
        monkeypatch.setattr(module, variable_modele, modele)
    monkeypatch.setattr(app_report, "_preparer_avec_contexte",
                        lambda *_: pytest.fail("Le contexte local ne doit pas compter une invite distante."))
    assert not hasattr(app_report, "make_local_report")
    monkeypatch.setattr(report, "classify_genre", lambda *_a, **_k: pytest.fail("Un deuxième appel de classification."))

    requetes = []
    reponses = []

    def service(requete):
        requetes.append(requete)
        if reponses:
            return reponses.pop(0)
        corps = json.loads(requete.content)
        gabarit = cr.charger_gabarit("generique")
        donnees = {rubrique.id: [] for rubrique in gabarit.rubriques}
        donnees["resume"] = "Le budget de la plateforme est validé."
        donnees[gabarit.rubriques[0].id] = [{"horodatage": "00:00:04", "texte": donnees["resume"]}]
        texte = json.dumps(donnees)
        if requete.url.host == "api.anthropic.com":
            return httpx.Response(200, json={"model": corps["model"], "stop_reason": "end_turn",
                                             "content": [{"type": "text", "text": texte}]})
        return httpx.Response(200, json={"model": corps["model"], "choices": [
            {"finish_reason": "stop", "message": {"content": texte}},
        ]})

    client = httpx.Client
    monkeypatch.setattr(cr.fournisseurs.httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(service), **kw))
    return chemin, meta, requetes, reponses


@pytest.mark.parametrize("provider", list(_MODELES))
def test_le_rapport_produit_conserve_modele_citations_et_provenance(simulation, provider):
    chemin, meta_source, requetes, _ = simulation
    _, _, modele, hote = _MODELES[provider]
    cle = "cle-mistral-de-la-demande" if provider == "mistral" else None
    resultat = report.generate_report(chemin.name, provider=provider, mistral_api_key=cle)
    [requete] = requetes
    assert requete.url.host == hote
    cle_envoyee = requete.headers["x-api-key"] if provider == "anthropic" else requete.headers["authorization"][7:]
    assert cle_envoyee == (cle or _CLE)
    assert json.loads(requete.content)["model"] == modele

    contenu = (chemin.parent / resultat["name"]).read_text(encoding="utf-8")
    meta, corps = library._split_frontmatter(contenu)
    assert meta["source_document_id"] == meta_source["id"]
    assert meta["pipeline"]["llm"]["provider"] == provider
    assert meta["pipeline"]["llm"]["model"] == modele
    assert meta["report_engine"] == "un_appel_v1"
    assert meta["pipeline"]["template"]["genre"] == "generique"
    assert "[source 00:00:04]" in corps
    assert "IA en ligne" in corps
    assert _CLE not in contenu and (cle is None or cle not in contenu)


@pytest.mark.parametrize("provider", list(_MODELES))
def test_cle_absente_et_quota_ne_basculent_pas(simulation, monkeypatch, provider):
    chemin, _, requetes, reponses = simulation
    nom_cle, *_ = _MODELES[provider]
    with monkeypatch.context() as modif:
        modif.setattr(config, nom_cle, "")
        with pytest.raises(cr.CleAbsente):
            report.generate_report(chemin.name, provider=provider)
        assert not requetes
    reponses.append(httpx.Response(429, headers={"Retry-After": "9"}, json={"secret": "erreur brute"}))
    with pytest.raises(cr.QuotaAtteint) as erreur:
        report.generate_report(chemin.name, provider=provider)
    assert len(requetes) == 1
    assert erreurs.code_de(erreur.value)[0] == "step.error.rateLimited"
    assert erreur.value.details["attente_annoncee_s"] == 9
    assert "erreur brute" not in str(erreur.value)


def test_ovh_exige_un_modele_et_reste_hors_registre_general(simulation, monkeypatch):
    chemin, _, requetes, _ = simulation
    monkeypatch.setattr(config, "OVH_CHAT_MODEL", "")
    with pytest.raises(cr.ModeleInconnu):
        report.generate_report(chemin.name, provider="ovh")
    assert not requetes
    assert llm.ovh_compte_rendu() is None
    with pytest.raises(llm.FournisseurInconnu):
        llm.valider_fournisseur("ovh")


def test_refus_ou_relecture_de_l_autorisation_avant_envoi(simulation, monkeypatch):
    chemin, _, requetes, reponses = simulation
    monkeypatch.setattr(library, "envoi_du_document", lambda *_: sensitivity.Envoi("ultra_confidential", "alice"))
    monkeypatch.setattr(sensitivity, "sensibilite_actuelle", lambda envoi: envoi.sensibilite)
    monkeypatch.setattr(sensitivity, "autorise", lambda *_: False)
    with pytest.raises(sensitivity.EnvoiRefuse):
        report.generate_report(chemin.name, provider="mistral")
    assert not requetes

    accords = iter([True, True, False])
    monkeypatch.setattr(sensitivity, "autorise", lambda *_: next(accords))
    reponses.append(httpx.Response(400, json={"message": "unsupported schema pattern"}))
    with pytest.raises(sensitivity.EnvoiRefuse):
        report.generate_report(chemin.name, provider="mistral")
    assert len(requetes) == 1


def test_reprise_du_rapport_prepare_sans_nouvel_envoi_et_lecture_d_un_ancien(simulation, monkeypatch, tmp_path):
    chemin, meta, requetes, _ = simulation
    points = {}
    (tmp_path / "reprise").mkdir()
    reprise = PointsReprise(tmp_path / "reprise", lambda point: points.update({point.etape: point}), points)
    ancienne_version = chemin.with_name("ancien CR.md")
    ancienne_version.write_text("---\ntype: report\nreport_engine: local_hybrid_v1\n---\n\nAncienne version.",
                                encoding="utf-8")
    meta_ancienne, corps_ancien = library._split_frontmatter(ancienne_version.read_text(encoding="utf-8"))
    assert meta_ancienne["report_engine"] == "local_hybrid_v1"
    assert "Ancienne version." in corps_ancien

    monkeypatch.setattr(library, "envoi_du_document", lambda *_: sensitivity.Envoi("ultra_confidential", "alice"))
    monkeypatch.setattr(sensitivity, "sensibilite_actuelle", lambda envoi: envoi.sensibilite)
    monkeypatch.setattr(sensitivity, "autorise", lambda *_: True)
    premier = report.generate_report(chemin.name, provider="ovh", reprise=reprise)
    meta_rapport, _ = library._split_frontmatter(premier["content"])
    assert meta_rapport["envoi_ultra_autorise"] is True
    assert meta_rapport["source_document_id"] == meta["id"]
    monkeypatch.setattr(sensitivity, "autorise", lambda *_: False)
    relu = report.generate_report(chemin.name, provider="ovh", reprise=reprise)
    assert relu == premier
    assert len(requetes) == 1
    assert ancienne_version.read_text(encoding="utf-8").endswith("Ancienne version.")
