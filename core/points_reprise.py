"""Écriture atomique des sorties rejouables d'un dépôt de la file."""

from __future__ import annotations

import fcntl
import hashlib
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Annotated, Callable, Literal, TypeVar

from pydantic import AfterValidator, BaseModel

from .artifact_policy import ArtifactAssessment
from .stt_base import Transcript


Etape = Literal["transcription", "locuteurs", "profil", "ecriture", "rapport_prepare", "compte_rendu", "resultat"]


def _nom_markdown(nom: str) -> str:
    if Path(nom).name != nom or not nom.endswith(".md") or "\0" in nom or "\\" in nom:
        raise ValueError("Nom de document invalide")
    return nom


NomMarkdown = Annotated[str, AfterValidator(_nom_markdown)]


class Reference(BaseModel):
    etape: Etape
    fichier: str
    sha256: str


class Transcription(BaseModel):
    document_id: str
    meeting_id: str
    nom_markdown: NomMarkdown
    date: datetime
    duree: float
    empreinte_pcm: str
    moteur: str
    modele: str | None
    ultra_autorise: bool
    texte: Transcript
    evaluation: ArtifactAssessment


class Locuteurs(BaseModel):
    texte: Transcript
    diarise: bool
    empreintes: dict[str, list[float]]
    erreur: str | None = None
    erreur_empreintes: str | None = None


class Profil(BaseModel):
    donnees: dict | None
    ultra_autorise: bool
    erreur: str | None = None


class FichierProduit(BaseModel):
    nom: NomMarkdown | Literal[""]


class RapportPrepare(BaseModel):
    id: str
    nom: NomMarkdown
    contenu: str
    genre: str
    generation: dict


class ResultatTraitement(BaseModel):
    resultat: dict


_Sortie = TypeVar("_Sortie", bound=BaseModel)


def ecrire_atomiquement(chemin: Path, donnees: bytes) -> None:
    descripteur, nom = tempfile.mkstemp(dir=chemin.parent, prefix=f".{chemin.name}.", suffix=".tmp")
    provisoire = Path(nom)
    try:
        with os.fdopen(descripteur, "wb") as fichier:
            fichier.write(donnees)
            fichier.flush()
            plein = getattr(fcntl, "F_FULLFSYNC", None)
            if plein is None:
                os.fsync(fichier.fileno())
            else:
                fcntl.fcntl(fichier.fileno(), plein)
        provisoire.replace(chemin)
        repertoire = os.open(chemin.parent, os.O_RDONLY)
        try:
            os.fsync(repertoire)
        finally:
            os.close(repertoire)
    finally:
        provisoire.unlink(missing_ok=True)


class PointsReprise:
    def __init__(self, dossier: Path, publier: Callable[[Reference], None],
                 references: dict[str, Reference]) -> None:
        self.dossier = dossier
        self.publier = publier
        self.references = references

    def lire(self, etape: Etape, type_sortie: type[_Sortie]) -> _Sortie | None:
        chemin = self.dossier / f"{etape}.json"
        try:
            donnees = chemin.read_bytes()
        except FileNotFoundError:
            if etape in self.references:
                raise
            return None
        empreinte = hashlib.sha256(donnees).hexdigest()
        reference = self.references.get(etape)
        if reference is not None and reference.sha256 != empreinte:
            raise ValueError(f"La sortie de l’étape {etape} a changé depuis son enregistrement.")
        sortie = type_sortie.model_validate_json(donnees)
        self.publier(Reference(etape=etape, fichier=chemin.name, sha256=empreinte))
        return sortie

    def ecrire(self, etape: Etape, sortie: BaseModel) -> None:
        chemin = self.dossier / f"{etape}.json"
        donnees = sortie.model_dump_json().encode()
        ecrire_atomiquement(chemin, donnees)
        self.publier(Reference(etape=etape, fichier=chemin.name, sha256=hashlib.sha256(donnees).hexdigest()))
