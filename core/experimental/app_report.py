"""Génération structurée et publication des comptes rendus du produit."""
from __future__ import annotations

from datetime import datetime
import json
import logging
import os
from pathlib import Path
from typing import Callable, Optional

from core import attente_quota, compte_rendu as cr, config, docid, erreurs, library, llm, messages, projects, provenance, semantic, writer_md
from core import report_citations
from core import sensitivity
from core.compte_rendu.erreurs import ContexteDepasse
from core.compte_rendu.fournisseurs import CLES, MAX_SORTIE_EN_LIGNE, MAX_SORTIE_LOCAL
from core.compte_rendu.rendu import A_VERIFIER
from core.llm_mlx import MlxLLMOutputLimitError
from core.points_reprise import PointsReprise, RapportPrepare, ecrire_atomiquement

from .chunking import lire_repliques

_MARGE_CONTEXTE = 512
_FUSION_REPLI_S = 15


def _fr(language: Optional[str]) -> bool:
    return (language or "fr").lower().startswith("fr")


def _publier_rapport(rapport: RapportPrepare, out_path: Path, src_path: Path | None, *, atomique: bool) -> dict:
    from core import telemetry

    warnings: list[str] = []
    contenu = rapport.contenu
    if atomique and out_path.exists():
        texte = out_path.read_text(encoding="utf-8")
        meta, _ = library._split_frontmatter(texte)
        if meta.get("id") == rapport.id:
            contenu = texte
        else:
            # Un autre dépôt a publié sous le nom réservé avant la coupure.
            out_path = out_path.with_stem(f"{out_path.stem}-{rapport.id}")
    if atomique:
        ecrire_atomiquement(out_path, contenu.encode())
    else:
        out_path = writer_md.write_md(contenu, out_path)
    telemetry.set_produced_artifact(rapport.id)
    library.sync_file(out_path)
    if src_path is not None:
        library.ecrire_champ_meta(src_path, "report_error", None)
    try:
        semantic.index_name(out_path.name)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"Compte rendu écrit mais absent de la recherche par le sens : {exc}")
        print(f"[app_report] indexation sémantique ignorée : {exc}")
    return {"name": out_path.name, "content": contenu, "genre": rapport.genre,
            "warnings": warnings or None, "generation": rapport.generation}


def _genre_de_la_reunion(
    src_path: Path | None, meta: dict, body: str, langue: str, *, provider: str, envoi: sensitivity.Envois,
    mistral_api_key: str | None = None, detail: dict | None = None, classer: bool = True,
) -> str:
    """Prend le genre du dossier réel. Seules les Visios non classées ont un genre par défaut."""
    from core import report

    projet = None
    if src_path is not None:
        try:
            projet = projects.load(src_path.parent)
        except projects.ProjectManifestError:
            pass
    if projet is not None:
        if projet.genre is not None:
            if detail is not None:
                detail.update(source="projet", brut=None)
            return projet.genre
        capture = meta.get("capture")
        if projet.kind == "inbox" and isinstance(capture, dict) and capture.get("mode") == "visio":
            if detail is not None:
                detail.update(source="visio", brut=None)
            return projects.GENRE_DEFAUT
    if not classer:
        # Le gabarit d'un rapport en ligne se décide avant l'unique génération distante.
        return "projet" if report.templates.est_type_reunion(report.type_du_profil(body)) else report.templates.GENERIC
    return report.classify_genre(body, langue, provider=provider, mistral_api_key=mistral_api_key,
                                 envoi=envoi, detail=detail)


def _preparer_avec_contexte(
    parole: str, meta: dict, genre: str, provider: str, modele: str,
) -> tuple[cr.Preparation, cr.Reglages, dict, dict]:
    gabarit = cr.charger_gabarit(genre)
    schema = cr.schema_json(gabarit)
    # Inkling garde le contexte de ses mesures ; le moteur provisoire, celui de son serveur.
    contexte = config.INKLING_NUM_CTX if provider == "inkling" else config.LLM_NUM_CTX_MAX
    reglages = cr.Reglages(modele=f"local:{modele}", max_sortie=MAX_SORTIE_LOCAL, contexte=contexte)
    for fusion_s in (0, _FUSION_REPLI_S):
        prep = cr.preparer_texte(parole, meta, gabarit, fusion_s=fusion_s)
        lus = llm.compter_invite_json(prep.systeme, prep.transcript, schema, provider=provider)
        compte = "tokenizer"
        if lus is None:
            compte = "estimation"
            lus = cr.estimer(
                prep, reglages, supplement_invite=json.dumps(schema, ensure_ascii=False),
            )["jetons_lus_estimes"]
        if lus + MAX_SORTIE_LOCAL + _MARGE_CONTEXTE <= contexte:
            mesure = {"compte": compte, "jetons_invite": lus, "fusion_s": fusion_s}
            return prep, reglages, schema, mesure
    raise ContexteDepasse("La transcription est trop longue pour que le modèle puisse en produire un compte rendu.")


def _produire_fournisseur(
    prep: cr.Preparation, reglages: cr.Reglages, provider: str, modele: str,
    envoi: sensitivity.Envois, mistral_api_key: str | None,
) -> tuple[cr.Resultat, bool]:
    from core import telemetry

    nom_cle = CLES[provider]
    cle = mistral_api_key if provider == "mistral" and mistral_api_key else getattr(config, nom_cle)
    env = {nom_cle: cle}
    if provider == "openai":
        env.update({nom: os.getenv(nom, "") for nom in ("OPENAI_ORG_ID", "OPENAI_PROJECT_ID")})

    ultra_autorise = False

    def avant_envoi(fournisseur: str, sort: bool) -> None:
        nonlocal ultra_autorise
        ultra_autorise |= sensitivity.autoriser_envoi(envoi, local=not sort, fournisseur=fournisseur)

    try:
        try:
            resultat = cr.produire(prep, reglages, jeton=cr.JETON_APPLICATION, avant_envoi=avant_envoi, env=env)
        except (KeyError, IndexError, TypeError, json.JSONDecodeError):
            raise cr.SortieInvalide("Le fournisseur n’a pas rendu une réponse structurée exploitable.") from None
    except cr.ErreurChaine as exc:
        if not isinstance(exc, cr.CleAbsente):
            mesure = getattr(exc, "mesure", {})
            telemetry.record_model_call(
                provider=provider, model=modele, status="error", error_code=erreurs.code_de(exc)[0],
                in_tok=mesure.get("jetons_lus"), out_tok=mesure.get("jetons_produits"),
                usage_source="provider_reported", served_model=mesure.get("modele_reel"),
            )
        raise
    mesure = resultat.mesure
    telemetry.record_model_call(
        provider=provider, model=modele, served_model=mesure.get("modele_reel"),
        latency_s=mesure.get("temps_s"), in_tok=mesure.get("jetons_lus"), out_tok=mesure.get("jetons_produits"),
        reasoning_tok=mesure.get("jetons_raisonnement"), usage_source="provider_reported",
    )
    return resultat, ultra_autorise


def make_structured_report(
    name: str,
    *,
    provider: str = llm.FOURNISSEUR_DEFAUT,
    mistral_api_key: str | None = None,
    progress: Optional[Callable[[float, object], None]] = None,
    reprise: PointsReprise | None = None,
) -> dict:
    """Produit le CR structuré et publie le Markdown du produit."""
    from core import report, telemetry

    item = library.get_transcript(name)
    if item is None:
        raise cr.FichierIntrouvable("Transcription introuvable")
    meta = item.get("meta") or {}
    src_path = library.transcript_path(name)
    target_dir = src_path.parent if src_path is not None else writer_md.OUTPUT_DIR
    if reprise:
        prepare = reprise.lire("rapport_prepare", RapportPrepare)
        if prepare:
            return _publier_rapport(prepare, target_dir / prepare.nom, src_path, atomique=True)

    provider = llm.fournisseur_compte_rendu(provider)
    local = llm.est_local(provider)
    envoi = library.envoi_du_document(name, meta)
    sensitivity.controler(envoi, local=local)
    identite = report._identity_fields(meta)
    body = item.get("body") or ""
    repliques = lire_repliques(report.spoken_markdown(body))
    if not repliques:
        raise cr.TranscriptNonCitable("La transcription n'a pas de réplique horodatée.")
    parole = "\n".join(replique.ligne() for replique in repliques)
    titre = library.titre_lisible(meta.get("title"), meta.get("source"), nom=name)
    langue = meta.get("language") or "fr"
    modele = llm.modele_compte_rendu(provider)
    # Le local écrit avec Inkling dans le processus ; le genre et le profilage restent au moteur choisi.
    moteur_cr = llm.moteur_compte_rendu(provider)
    if moteur_cr != provider:
        modele = llm.modele_servi(moteur_cr)
    if not modele:
        raise cr.ModeleInconnu("Aucun modèle n’est configuré pour ce fournisseur.")
    fournisseur_natif = provider in CLES

    def generer(prep: cr.Preparation, reglages: cr.Reglages) -> tuple[str, dict]:
        try:
            if moteur_cr == "inkling":
                llm.unload("mlx")  # le serveur du genre rend sa mémoire avant qu'Inkling ne charge la sienne
            donnees = llm.chat_json(prep.systeme, prep.transcript, provider=moteur_cr,
                                     model=modele, max_tokens=reglages.max_sortie, schema=schema,
                                     retries=0, temperature=0, seed=1, envoi=envoi,
                                     **({"recontroler_aux_essais": True} if not local else {}))
        except MlxLLMOutputLimitError:
            raise cr.SortieTronquee("Le modèle a atteint son plafond de sortie.") from None
        except llm.LLMMalformedOutputError as exc:
            if exc.finish_reason == "length":
                raise cr.SortieTronquee("Le modèle a atteint son plafond de sortie.") from None
            raise cr.SortieInvalide("La réponse du modèle n'est pas un objet JSON exploitable.") from None
        except llm.LLMError:
            if not local:
                raise
            raise cr.ServeurInjoignable("Le moteur local n'a pas rendu de réponse exploitable.") from None
        mesure = dict(mesure_invite)
        if moteur_cr == "inkling":
            # Le chargement, la génération et la mémoire de MLX sont mesurés dans le processus.
            mesure.update(getattr(llm.moteur("inkling"), "derniere_mesure", {}) or {})
        modeles_servis = getattr(execution, "modeles_servis", None)
        if modeles_servis:
            mesure["modele_reel"] = modeles_servis[-1]
        return json.dumps(donnees, ensure_ascii=False), mesure

    with telemetry.execution(kind="report", document_id=meta.get("id"), meeting_id=meta.get("meeting_id"),
                             project_id=meta.get("project_id"), provider=provider, model=modele) as execution, \
            attente_quota.suivre(progress) as avancer:
        avancer(0.05, messages.compte_rendu_extraction())
        with telemetry.stage("genre"):
            genre = _genre_de_la_reunion(src_path, meta, body, langue, provider=provider, envoi=envoi, classer=local)
        avancer(0.15, messages.compte_rendu_organisation())
        metadonnees = {**meta, "title": titre}
        if local:
            prep, reglages, schema, mesure_invite = _preparer_avec_contexte(
                parole, metadonnees, genre, moteur_cr, modele,
            )
        else:
            gabarit = cr.charger_gabarit(genre)
            prep = cr.preparer_texte(parole, metadonnees, gabarit)
            schema = cr.schema_json(gabarit)
            mesure_invite = {}
            # Les autres moteurs du produit restent derrière la façade LLM, qui contrôle aussi les modèles gratuits.
            prefixe = provider if fournisseur_natif else "local"
            reglages = cr.Reglages(modele=f"{prefixe}:{modele}", max_sortie=MAX_SORTIE_EN_LIGNE)
        avancer(0.2, messages.compte_rendu_redaction())
        with telemetry.stage("report"):
            try:
                if fournisseur_natif:
                    resultat, ultra_autorise = _produire_fournisseur(
                        prep, reglages, provider, modele, envoi, mistral_api_key,
                    )
                else:
                    try:
                        resultat = cr.produire(prep, reglages, jeton=cr.JETON_APPLICATION, generer=generer)
                    finally:
                        if moteur_cr == "inkling":
                            llm.unload("inkling")  # rendu à la fin de chaque compte rendu, avant tout pyannote
                    ultra_autorise = bool(getattr(execution, "envoi_ultra_autorise", False))
            except (cr.SortieTronquee, cr.SortieInvalide) as exc:
                dossier = (reprise.dossier / "diagnostic_compte_rendu" if reprise else
                           config.CACHE_DIR / "echecs_compte_rendu" / identite["source_document_id"])
                try:
                    cr.ecrire_echec(exc, dossier)
                except OSError:
                    logging.getLogger(__name__).warning("Diagnostic d'échec du compte rendu indisponible")
                raise

        identifiant = docid.nouveau()
        contenu = _assembler_rapport_structure(
            resultat, name, identite, langue, identifiant, provider=provider, local=local,
            ultra_autorise=ultra_autorise,
        )
        chemin = writer_md.unique_path(f"{titre} — CR", target_dir)
        rapport = RapportPrepare(id=identifiant, nom=chemin.name, contenu=contenu, genre=genre,
                                 generation={"engine": "un_appel_v1", **resultat.mesure})
        if reprise:
            reprise.ecrire("rapport_prepare", rapport)
        return _publier_rapport(rapport, chemin, src_path, atomique=reprise is not None)


def _assembler_rapport_structure(resultat: cr.Resultat, nom: str, identite: dict[str, str],
                                langue: str, identifiant: str, *, provider: str, local: bool,
                                ultra_autorise: bool) -> str:
    meta = resultat.meta
    date = datetime.now()
    francais = _fr(langue)
    genre = resultat.gabarit.id
    titre = meta["title"]
    front = {
        "id": identifiant, **identite, "title": f"{titre} — compte rendu" if francais else f"{titre} — report",
        "date": date.date().isoformat(), "type": "report", "source_transcript": nom,
        "sensitivity": library.sensibilite_effective(meta.get("sensitivity"), meta.get("meeting_id"),
                                                     meta.get("project_id")),
        "language": langue, "model": resultat.etiquette, "generated_at": date.isoformat(timespec="seconds"),
        "envoi_ultra_autorise": True if ultra_autorise else None,
        "genre": genre, "report_engine": "un_appel_v1",
        "pipeline": provenance.rapport_structure(source_pipeline=meta.get("pipeline"), provider=provider,
                                                 model=resultat.etiquette, language=langue, genre=genre,
                                                 version=resultat.gabarit.version),
    }
    if (modele_reel := resultat.mesure.get("modele_reel")) and modele_reel != resultat.etiquette:
        front["models_served"] = [modele_reel]
    _, _, corps = resultat.markdown.partition("\n\n")
    entete = f"# Compte rendu — {titre}" if francais else f"# Report — {titre}"
    if francais:
        lieu = "local" if local else "en ligne"
        mention = f"Rédigé par un modèle d'IA {lieu}, il peut se tromper : vérifiez les citations."
    else:
        lieu = "local" if local else "online"
        article = "a" if local else "an"
        mention = f"Written by {article} {lieu} AI model. It can make mistakes. Check the citations."
    avis = [report_citations.GENERATED_NOTICE_MARKER]
    douteuses = sum(v["verdict"] in A_VERIFIER for v in resultat.verifs)
    if douteuses:
        avis.append(f"- Citations à vérifier : {douteuses}." if francais else f"- Citations to check: {douteuses}.")
    return writer_md._yaml_frontmatter(front) + "\n\n" + "\n\n".join((entete, mention, corps.strip(), *avis)) + "\n"
