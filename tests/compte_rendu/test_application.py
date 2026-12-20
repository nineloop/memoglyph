"""Le chemin produit garde la publication et la règle d'envoi du compte rendu."""

import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core import compte_rendu as cr, config, docid, erreurs, library, llm, projects, report, semantic, sensitivity
from core.experimental import app_report
from core.points_reprise import PointsReprise


@pytest.fixture
def source(tmp_path, monkeypatch):
    chemin = tmp_path / "source.md"
    chemin.write_text("Source", encoding="utf-8")
    meta = {
        "id": docid.nouveau(), "meeting_id": docid.nouveau(), "project_id": docid.nouveau(),
        "title": "Budget de la plateforme", "language": "fr",
    }
    body = "## Transcript\n\nCamille [00:04] Le budget de la plateforme est validé."
    monkeypatch.setattr(library, "get_transcript", lambda _nom: {"meta": meta, "body": body})
    monkeypatch.setattr(library, "transcript_path", lambda _nom: chemin)
    monkeypatch.setattr(library, "sync_file", lambda _chemin: None)
    monkeypatch.setattr(library, "sensibilite_effective", lambda *a: sensitivity.ULTRA_CONFIDENTIEL)
    monkeypatch.setattr(library, "ecrire_champ_meta", lambda *a: None)
    monkeypatch.setattr(semantic, "index_name", lambda _nom: None)
    monkeypatch.setattr(library, "envoi_du_document", lambda *a: sensitivity.Envoi(sensitivity.ULTRA_CONFIDENTIEL, None))
    return chemin, meta


def test_generer_le_compte_rendu_local_structure(source, monkeypatch):
    chemin, meta_source = source
    gabarit = cr.charger_gabarit("generique")
    donnees = {rubrique.id: [] for rubrique in gabarit.rubriques}
    donnees["resume"] = "Le budget de la plateforme est validé."
    rubrique = gabarit.rubriques[0]
    donnees[rubrique.id] = [{"horodatage": "00:00:04", "texte": donnees["resume"]}]

    def generer(_systeme, transcription, **options):
        assert transcription == "[00:00:04] Camille : Le budget de la plateforme est validé."
        assert options["schema"] == cr.schema_json(gabarit)
        assert options["retries"] == 0
        return donnees

    monkeypatch.setattr(llm, "est_local", lambda _fournisseur: True)
    monkeypatch.setattr(llm, "chat_json", generer)
    monkeypatch.setattr(report, "classify_genre", lambda *a, **k: "generique")
    resultat = report.generate_report(chemin.name, provider="mlx")

    contenu = (chemin.parent / resultat["name"]).read_text(encoding="utf-8")
    meta, corps = library._split_frontmatter(contenu)
    assert meta["source_document_id"] == meta_source["id"]
    assert meta["report_engine"] == "un_appel_v1"
    assert "Rédigé par un modèle d'IA local" in corps
    assert "[source 00:00:04]" in corps
    assert "<!-- memoglyph:evidence -->" not in corps


def test_en_ligne_ultra_confidentiel_refuse_avant_la_chaine(source, monkeypatch):
    chemin, _ = source
    appels = []
    monkeypatch.setattr(cr, "produire", lambda *a, **k: appels.append("produire"))
    monkeypatch.setattr(sensitivity, "_resolveur", sensitivity._jamais)

    with pytest.raises(sensitivity.EnvoiRefuse):
        report.generate_report(chemin.name, provider="mistral")

    assert appels == []


def test_le_budget_estime_le_schema_si_le_tokenizer_est_absent(monkeypatch):
    from core import llm_mlx

    repo = "exemple-modele/tokenizer-absent"
    monkeypatch.setattr(config, "MLX_LLM_MODEL", repo)
    cache = Mock(return_value=None)
    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(try_to_load_from_cache=cache))
    monkeypatch.setattr(llm_mlx, "_tokenizer_local", lambda *_: pytest.fail("Aucun snapshot dans le cache"))
    prep, reglages, schema, mesure = app_report._preparer_avec_contexte(
        "[00:00:04] Camille : Budget validé.", {"language": "fr"}, "generique", "mlx", repo,
    )
    cache.assert_called_once_with(repo, "tokenizer_config.json")
    avec_schema = prep.systeme + prep.transcript + json.dumps(schema, ensure_ascii=False)
    assert mesure == {"compte": "estimation", "jetons_invite": len(avec_schema.encode()) // 2, "fusion_s": 0}
    assert reglages.max_sortie == 8_000


def test_le_tokenizer_local_compte_la_directive_reellement_envoyee(tmp_path, monkeypatch):
    from core import llm_mlx

    moteur = llm_mlx.MlxEngine(model=str(tmp_path), gabarit={"enable_thinking": False})
    tokenizer = Mock()
    tokenizer.apply_chat_template.return_value = [1, 2, 3]
    ouvrir = Mock(return_value=tokenizer)
    monkeypatch.setattr(llm_mlx, "_tokenizer_local", ouvrir)
    demarrer = Mock()
    envoyer = Mock(return_value={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]})
    monkeypatch.setattr(moteur, "_assurer_serveur", demarrer)
    monkeypatch.setattr(moteur, "_completion", envoyer)
    schema = {"type": "object", "properties": {"résumé": {"type": "string"}}}

    assert moteur.compter_invite_json("Système", "Réunion", schema) == 3
    ouvrir.assert_called_once_with(tmp_path.resolve())
    demarrer.assert_not_called()
    envoyer.assert_not_called()

    assert moteur.chat_json("Système", "Réunion", schema=schema, max_tokens=8_000) == {}
    directive, utilisateur = envoyer.call_args.args
    assert json.dumps(schema, ensure_ascii=False) in directive
    tokenizer.apply_chat_template.assert_called_once_with(
        [{"role": "system", "content": directive}, {"role": "user", "content": utilisateur}],
        tokenize=True, return_dict=False, add_generation_prompt=True, enable_thinking=False,
    )


def test_le_repli_compact_preserve_l_heure_de_la_ligne_citee(source, monkeypatch):
    chemin, meta = source
    phrase = "Les brouillons validés sont déposés dans le dossier partagé."
    body = f"## Transcript\n\nCamille [00:04] Commençons la réunion.\nCamille [00:16] {phrase}"
    monkeypatch.setattr(library, "get_transcript", lambda _nom: {"meta": meta, "body": body})
    # Le compte rendu local écrit avec Inkling : son contexte est INKLING_NUM_CTX.
    monkeypatch.setattr(config, "INKLING_NUM_CTX", 9_000)
    invites = []

    def compter(_systeme, invite, schema, **_options):
        assert schema == cr.schema_json(cr.charger_gabarit("generique"))
        invites.append(invite)
        return 500 if len(invites) == 1 else 488

    def generer(_systeme, invite, **options):
        assert invite == f"[00:00:04] Camille : Commençons la réunion. {phrase}"
        assert options["max_tokens"] == 8_000
        donnees = {rubrique.id: [] for rubrique in cr.charger_gabarit("generique").rubriques}
        return {**donnees, "resume": phrase, "points_principaux": [{"texte": phrase, "horodatage": "00:00:04"}]}

    monkeypatch.setattr(report, "classify_genre", lambda *a, **k: "generique")
    monkeypatch.setattr(llm, "compter_invite_json", compter)
    monkeypatch.setattr(llm, "chat_json", generer)
    resultat = report.generate_report(chemin.name, provider="mlx")

    assert len(invites) == 2 and "[00:00:16]" in invites[0]
    assert resultat["generation"]["compte"] == "tokenizer"
    assert resultat["generation"]["jetons_invite"] == 488
    assert resultat["generation"]["fusion_s"] == 15
    assert resultat["generation"]["heures_reparees"]["R3 début de groupe"] == 1
    assert "[source 00:00:16]" in resultat["content"]


@pytest.mark.parametrize("provider", ["mlx", "mistral"])
@pytest.mark.parametrize("kind, capture, attendu", [
    ("regular", "visio", "steerco"),
    ("inbox", "visio", "projet"),
    ("inbox", "replay", "webinar"),
    ("inbox", None, "webinar"),
    ("illisible", "visio", "webinar"),
], ids=["projet", "non-classe-visio", "non-classe-replay", "non-classe-depot", "projet-illisible"])
def test_genre_du_projet_ou_de_la_capture(source, monkeypatch, provider, kind, capture, attendu):
    chemin, meta = source
    if kind == "illisible":
        projects.manifest_path(chemin.parent).write_text("[", encoding="utf-8")
    else:
        projects.create(chemin.parent, name="Projet test", kind=kind, genre="steerco")
    if capture:
        meta["capture"] = {"mode": capture}
    classifieur = Mock(return_value="webinar")
    monkeypatch.setattr(report, "classify_genre", classifieur)
    monkeypatch.setattr(library, "envoi_du_document", lambda *a: sensitivity.Envoi("standard", None))

    attendu = "generique" if provider == "mistral" and attendu == "webinar" else attendu
    gabarit = cr.charger_gabarit(attendu)
    donnees = {rubrique.id: [] for rubrique in gabarit.rubriques}
    donnees["resume"] = "Le budget de la plateforme est validé."
    if provider == "mlx":
        generer = Mock(return_value=donnees)
        monkeypatch.setattr(llm, "chat_json", generer)
    else:
        generer = Mock(return_value=(json.dumps(donnees), {}))
        monkeypatch.setattr(cr.chaine, "appeler", generer)

    resultat = report.generate_report(chemin.name, provider=provider)

    assert resultat["genre"] == attendu
    if attendu == "webinar":
        classifieur.assert_called_once()
        assert classifieur.call_args.kwargs["provider"] == provider
    else:
        classifieur.assert_not_called()
    if provider == "mlx":
        assert generer.call_args.kwargs["schema"] == cr.schema_json(gabarit)
    else:
        assert generer.call_args.args[0] == "mistral"
        assert generer.call_args.args[4] == gabarit
    generer.assert_called_once()


def test_une_citation_apres_la_fin_de_l_audio_est_a_verifier(source, monkeypatch):
    chemin, meta = source
    meta["duration"] = "00:00:05"
    phrases = "Le budget de la plateforme est validé."
    gabarit = cr.charger_gabarit("generique")
    donnees = {rubrique.id: [] for rubrique in gabarit.rubriques}
    donnees["resume"] = phrases
    donnees[gabarit.rubriques[0].id] = [{"texte": phrases, "horodatage": "00:00:06"}]
    monkeypatch.setattr(llm, "est_local", lambda _: True)
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: donnees)
    monkeypatch.setattr(report, "classify_genre", lambda *a, **k: "generique")

    resultat = report.generate_report(chemin.name, provider="mlx")

    citations = resultat["generation"]["citations"]
    assert citations["juste"] == 0 and citations["absente"] == 1
    assert resultat["generation"]["heures_reparees"]["total"] == 0
    assert "[source 00:00:06] ⚠ _heure à vérifier_" in resultat["content"]
    avis = resultat["content"].split("<!-- memoglyph:generated-notices -->", 1)[1]
    assert "Citations à vérifier : 1." in avis


@pytest.mark.parametrize("avec_reprise", [True, False])
def test_sortie_invalide_produit_un_echec_type_et_un_diagnostic_masque(source, tmp_path, monkeypatch, avec_reprise):
    chemin, meta = source
    cache = tmp_path / "cache"
    monkeypatch.setattr(config, "CACHE_DIR", cache)
    points = []
    depot = tmp_path / "depot"
    reprise = PointsReprise(depot, points.append, {}) if avec_reprise else None
    echo = "Authorization: Bearer essai-secret. Transcription répétée."
    appels = []

    def generer(*_args, **options):
        appels.append(options["retries"])
        return {"resume": echo}

    monkeypatch.setattr(llm, "est_local", lambda _fournisseur: True)
    monkeypatch.setattr(llm, "chat_json", generer)
    monkeypatch.setattr(report, "classify_genre", lambda *a, **k: "generique")

    with pytest.raises(cr.SortieInvalide) as capture:
        report.generate_report(chemin.name, provider="mlx", reprise=reprise)

    assert erreurs.code_de(capture.value) == ("step.error.malformedOutput", {})
    assert appels == [0] and points == []
    assert list(tmp_path.glob("*.md")) == [chemin]
    assert echo not in str(capture.value)
    dossier = depot / "diagnostic_compte_rendu" if avec_reprise else cache / "echecs_compte_rendu" / meta["id"]
    assert json.loads((dossier / "cr.json").read_text()) == {"code": "cr.sortie.invalide"}
    assert json.loads((dossier / "mesure.json").read_text()) == {
        "code": "cr.sortie.invalide", "json_valide": False, "lignes_transcript": 1,
    }
