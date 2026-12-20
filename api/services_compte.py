"""Choix de services et résolution des demandes implicites du compte."""

from pathlib import Path

from core import config, llm, projects, sensitivity, stt

ASSISTANT_LOCAL = "local"


def mistral_transcription_pret() -> bool:
    return bool(config.MISTRAL_API_KEY)


def proprietaire_du_dossier(dossier: Path) -> str | None:
    try:
        return projects.load(dossier).owner
    except projects.ProjectManifestError:
        return None


def moteur_transcription(choix: object, niveau: object, proprietaire: str | None) -> str:
    if choix in ("whisper", "cohere"):
        return choix
    if choix == "mistral" and mistral_transcription_pret():
        if not sensitivity.cloud_refuse(niveau, local=False) or sensitivity.autorise(proprietaire):
            return "mistral"
    return stt.DEFAULT_ENGINE


def fournisseur_connu(choix: object) -> bool:
    return isinstance(choix, str) and choix in llm.MOTEURS and choix not in llm.HORS_INTERFACE


def fournisseur_assistant(choix: object) -> str:
    if isinstance(choix, str) and fournisseur_connu(choix) and not llm.est_local(choix) and llm.pret_declare(choix):
        return choix
    return ASSISTANT_LOCAL


def fournisseur_local() -> str | None:
    """Une valeur implicite ne peut rejoindre qu'un moteur sur la boucle locale."""
    defaut = llm.FOURNISSEUR_DEFAUT
    if llm.est_local(defaut):
        return defaut
    return next(
        (nom for nom in llm.MOTEURS if fournisseur_connu(nom) and llm.est_local(nom) and llm.pret_declare(nom)),
        None,
    )


def vue(reglages: dict, niveau: object, proprietaire: str | None) -> dict:
    rapport = reglages["compte_rendu"]
    assistant = reglages["assistant"]
    transcription = reglages["transcription"]
    return {
        "transcription": transcription if transcription in ("whisper", "cohere", "mistral") else stt.DEFAULT_ENGINE,
        "compte_rendu": rapport if fournisseur_connu(rapport) else llm.FOURNISSEUR_DEFAUT,
        "assistant": assistant if fournisseur_connu(assistant) else ASSISTANT_LOCAL,
        "transcription_effective": moteur_transcription(transcription, niveau, proprietaire),
        "assistant_effectif": fournisseur_assistant(assistant),
        "mistral_transcription_pret": mistral_transcription_pret(),
    }
