"""Conserve les dépôts laissés par la file en mémoire de la v1.3.1."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import tempfile
from pathlib import Path
from stat import S_ISREG

from core.points_reprise import ecrire_atomiquement

from . import auth, portee
from .file_attente import Depot, FileAttente, OptionsTranscription
from .jobs import plan_etapes


_JOURNAL = logging.getLogger(__name__)


def _copier(source: Path, cible: Path, creation: float) -> str | None:
    """Publie une copie complète et évite d'écraser une source différente déjà en place."""
    if cible.is_symlink() or cible.parent.is_symlink() or cible.parent.parent.is_symlink():
        return None
    cible.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    empreinte = hashlib.sha256()
    with tempfile.NamedTemporaryFile(dir=cible.parent, prefix=".migration-", delete=False) as fichier:
        provisoire = Path(fichier.name)
        try:
            with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as lecture:
                info = os.fstat(lecture.fileno())
                if not S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_size or info.st_mtime <= creation:
                    return None
                for bloc in iter(lambda: lecture.read(1 << 20), b""):
                    fichier.write(bloc)
                    empreinte.update(bloc)
            fichier.flush()
            os.fsync(fichier.fileno())
            if cible.exists():
                if not cible.is_file():
                    return None
                with cible.open("rb") as lecture:
                    if hashlib.file_digest(lecture, "sha256").hexdigest() != empreinte.hexdigest():
                        return None
            else:
                provisoire.replace(cible)
                repertoire = os.open(cible.parent, os.O_RDONLY)
                try:
                    os.fsync(repertoire)
                finally:
                    os.close(repertoire)
            return empreinte.hexdigest()
        finally:
            provisoire.unlink(missing_ok=True)


def _dossiers(uploads: Path) -> list[Path]:
    if uploads.is_symlink() or uploads.parent.is_symlink() or not uploads.is_dir():
        return []
    return sorted(d for d in uploads.iterdir()
                  if re.fullmatch(r"[0-9a-f]{12}", d.name) and not d.is_symlink() and d.is_dir()
                  and not os.path.lexists(uploads / f".envoi-retenu-{d.name}"))


def _recuperer(file: FileAttente, dossiers: list[Path]) -> list[Depot]:
    # La v1.3.1 n'enregistrait ni le compte ni les choix du traitement. Une
    # installation où plusieurs comptes ont pu déposer garde ses fichiers hors API.
    unique = auth.compte_unique_actif()
    if unique is None:
        return []
    compte, creation = unique
    projet = portee.non_classe(compte)
    if projet is None:
        return []
    depots = []
    for dossier in dossiers:
        fichiers = list(dossier.iterdir())
        if len(fichiers) != 1:
            continue
        source = fichiers[0]
        if source.is_symlink() or not source.is_file() or "\\" in source.name:
            continue
        empreinte = _copier(source, file.racine / dossier.name / "source" / source.name, creation.timestamp())
        if empreinte is None:
            continue
        depots.append(Depot(
            id=dossier.name, compte_id=compte.id, titre=source.stem,
            projet_id=projet.id, projet_nom=projet.name, empreinte=empreinte, empreinte_source=empreinte,
            plan=plan_etapes(diarize=False, profile=False),
            options=OptionsTranscription(fichier=source.name, moteur="whisper", fournisseur="ollama",
                                         diariser=False, profiler=False, horodatages=True,
                                         sensibilite="ultra_confidential"),
        ))
    return depots


def importer_v131(file: FileAttente, uploads: Path, releve: Path) -> None:
    existants = file.migration_v131()
    if existants is None:
        return
    dossiers = [d for d in _dossiers(uploads) if d.name not in existants]
    if releve.is_file() and not releve.is_symlink():
        ecrire_atomiquement(file.racine / ".releve-v1.3.1.json", releve.read_bytes())
    depots = _recuperer(file, dossiers) if dossiers else []
    file.enregistrer_migration_v131(depots)
    restants = len(dossiers) - len(depots)
    if restants:
        _JOURNAL.warning("Migration v1.3.1 : %d dépôt(s) conservé(s) dans le dossier des anciens envois.", restants)
