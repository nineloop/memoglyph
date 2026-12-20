"""État durable des dépôts de transcription et des régénérations de compte rendu."""

from __future__ import annotations

import os
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Annotated, Callable, Iterator, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core import sqlite_db, usage_store
from core.points_reprise import NomMarkdown, Reference

from .jobs import GROUPES_COMPTE_RENDU


Etat = Literal["en_attente", "en_cours", "termine", "echec", "bloque", "annule", "a_reprendre", "attend_decision"]
Identifiant = Annotated[str, Field(pattern=r"^[0-9a-f]{12}$")]


def source_transcription(dossier: Path, fichier: str) -> Path | None:
    """Source régulière du dépôt, confinée à son dossier source."""
    source = dossier / "source" / fichier
    if source.is_symlink() or source.resolve().parent != dossier.resolve() / "source" or not source.is_file():
        return None
    return source


class OptionsTranscription(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nature: Literal["transcription"] = "transcription"
    fichier: str
    moteur: str
    moteur_implicite: bool = False
    langue: str | None = None
    langue_secours: str | None = None
    fournisseur: str
    diariser: bool
    profiler: bool
    horodatages: bool
    sensibilite: str
    capture: dict[str, str] | None = None

    @model_validator(mode="before")
    @classmethod
    def ignorer_ancien_rapport(cls, options: object) -> object:
        if isinstance(options, dict) and "rapport" in options:
            options = options.copy()
            options.pop("rapport")
        return options

    @field_validator("fichier")
    @classmethod
    def nom_simple(cls, nom: str) -> str:
        if not nom or nom in {".", ".."} or Path(nom).name != nom or "\\" in nom or "\0" in nom:
            raise ValueError("Nom de fichier invalide")
        return nom


class OptionsCompteRendu(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nature: Literal["compte_rendu"] = "compte_rendu"
    document_id: str
    nom_transcript: str
    fournisseur: str


class OptionsRelanceVoix(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nature: Literal["relance_voix"] = "relance_voix"
    document_id: str
    nom_transcript: NomMarkdown
    empreinte_document: str


class ReunionExistante(BaseModel):
    name: str
    project_id: str
    titre: str


class Depot(BaseModel):
    """Paramètres rejouables. La clé transmise par HTTP reste en mémoire du serveur."""

    model_config = ConfigDict(extra="forbid")

    id: Identifiant
    compte_id: str
    jeton_id: str | None = None
    capture_id: str | None = None
    empreinte: str | None = None
    empreinte_source: str | None = None
    titre: str
    nature_exposee: str = "transcription"
    projet_id: str | None = None
    projet_nom: str = ""
    plan: list[str]
    options: Annotated[OptionsTranscription | OptionsCompteRendu | OptionsRelanceVoix, Field(discriminator="nature")]
    cle_fournie: bool = False
    reunion_existante: ReunionExistante | None = None


class Suivi(BaseModel):
    progression: float = 0.0
    message: str = ""
    message_code: str | None = None
    message_params: dict = Field(default_factory=dict)
    repli_mistral: bool = False
    etape: str | None = None
    finies: list[str] = Field(default_factory=list)
    points: dict[str, Reference] = Field(default_factory=dict)
    erreur: str | None = None
    erreur_code: str | None = None
    erreur_params: dict = Field(default_factory=dict)
    # Le résultat entier est écrit dans le dossier du traitement, à côté des autres artefacts.
    reunion: dict[str, str] | None = None


class Traitement(BaseModel):
    ordre: int
    etat: Etat
    priorite: int
    depose: float
    commence: float | None = None
    dernier_progres: float | None = None
    depot: Depot
    suivi: Suivi


_SCHEMA = """
CREATE TABLE IF NOT EXISTS traitements (
    ordre INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    compte_id TEXT NOT NULL,
    jeton_id TEXT,
    capture_id TEXT,
    empreinte TEXT,
    etat TEXT NOT NULL CHECK (etat IN ('en_attente', 'en_cours', 'termine', 'echec',
                                      'bloque', 'annule', 'a_reprendre', 'attend_decision')),
    priorite INTEGER NOT NULL,
    depose REAL NOT NULL,
    commence REAL,
    dernier_progres REAL,
    depot TEXT NOT NULL,
    suivi TEXT NOT NULL DEFAULT '{}'
);
CREATE UNIQUE INDEX IF NOT EXISTS creneau_unique ON traitements(etat) WHERE etat = 'en_cours';
CREATE UNIQUE INDEX IF NOT EXISTS empreinte_active ON traitements(compte_id, empreinte)
    WHERE etat IN ('en_attente', 'en_cours', 'attend_decision') AND empreinte IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS capture_active ON traitements(compte_id, capture_id)
    WHERE etat IN ('en_attente', 'en_cours', 'termine', 'attend_decision') AND capture_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS relance_voix_active ON traitements(json_extract(depot, '$.options.document_id'))
    WHERE json_extract(depot, '$.options.nature') = 'relance_voix' AND etat IN ('en_attente', 'en_cours', 'a_reprendre');
CREATE INDEX IF NOT EXISTS traitements_par_etat ON traitements(etat, priorite, ordre);
CREATE INDEX IF NOT EXISTS traitements_par_compte ON traitements(compte_id, ordre DESC);
"""

_CHAMPS = "ordre, etat, priorite, depose, commence, dernier_progres, depot, suivi"
_ETAPES_ANCIEN_RAPPORT = {*GROUPES_COMPTE_RENDU, "compte_rendu"}


def _traitement(ligne: sqlite3.Row) -> Traitement:
    champs = dict(ligne)
    depot = Depot.model_validate_json(champs["depot"])
    suivi = Suivi.model_validate_json(champs["suivi"])
    if isinstance(depot.options, OptionsTranscription):
        # Le plan et la progression des anciens dépôts peuvent encore annoncer ce rapport.
        depot.plan = [etape for etape in depot.plan if etape not in _ETAPES_ANCIEN_RAPPORT]
        suivi.finies = [etape for etape in suivi.finies if etape not in _ETAPES_ANCIEN_RAPPORT]
        if suivi.etape in _ETAPES_ANCIEN_RAPPORT:
            suivi.etape = None
    champs["depot"], champs["suivi"] = depot, suivi
    return Traitement.model_validate(champs)


class FileAttente:
    """Transactions brèves. Aucun appel de modèle ne se fait avec la base verrouillée."""

    def __init__(self, base: Path | None = None, *, horloge: Callable[[], float] = time.time) -> None:
        self.base = base if base is not None else usage_store.usage_db_path().with_name("file.sqlite")
        self.racine = self.base.parent / "traitements"
        self.horloge = horloge
        self.racine.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.close(os.open(self.base, os.O_CREAT | os.O_WRONLY, 0o600))
        with self._connexion() as con:
            con.executescript(_SCHEMA)

    @contextmanager
    def _connexion(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite_db.connect(self.base)) as con, con:
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA synchronous = FULL")
            con.execute("PRAGMA fullfsync = ON")
            yield con

    def deposer(self, depot: Depot) -> Traitement:
        etat = "attend_decision" if depot.reunion_existante else "en_attente"
        priorite = 1 if depot.options.nature == "compte_rendu" else 2
        with self._connexion() as con:
            ligne = con.execute(
                f"""INSERT INTO traitements (id, compte_id, jeton_id, capture_id, empreinte, etat, priorite, depose, depot)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING {_CHAMPS}""",  # noqa: S608 — colonnes fixes
                (depot.id, depot.compte_id, depot.jeton_id, depot.capture_id, depot.empreinte,
                 etat, priorite, self.horloge(), depot.model_dump_json()),
            ).fetchone()
            return _traitement(ligne)

    def migration_v131(self) -> set[str] | None:
        """Identifiants déjà attribués, ou None quand la migration est terminée."""
        with self._connexion() as con:
            if con.execute("PRAGMA user_version").fetchone()[0] >= 1:
                return None
            return {ligne["id"] for ligne in con.execute("SELECT id FROM traitements")}

    def enregistrer_migration_v131(self, depots: list[Depot]) -> None:
        # Le superviseur détient son verrou depuis la lecture de la version.
        with self._connexion() as con:
            con.execute("BEGIN IMMEDIATE")
            con.executemany(
                """INSERT INTO traitements (id, compte_id, empreinte, etat, priorite, depose, depot)
                   VALUES (?, ?, ?, 'a_reprendre', 0, ?, ?)""",
                [(d.id, d.compte_id, d.empreinte, self.horloge(), d.model_dump_json()) for d in depots],
            )
            con.execute("PRAGMA user_version = 1")

    def lire(self, identifiant: str, compte_id: str) -> Traitement | None:
        with self._connexion() as con:
            ligne = con.execute(
                f"SELECT {_CHAMPS} FROM traitements WHERE id = ? AND compte_id = ?",  # noqa: S608
                (identifiant, compte_id),
            ).fetchone()
            return _traitement(ligne) if ligne else None

    def lister(self, compte_id: str, jeton_id: str | None, *, historique: int) -> list[Traitement]:
        with self._connexion() as con:
            lignes = con.execute(
                f"""SELECT {_CHAMPS} FROM traitements
                    WHERE compte_id = ? AND (? IS NULL OR jeton_id = ?)
                      AND (etat <> 'termine' OR ordre IN (
                          SELECT ordre FROM traitements WHERE compte_id = ? AND etat = 'termine'
                          AND (? IS NULL OR jeton_id = ?) ORDER BY ordre DESC LIMIT ?))
                    ORDER BY ordre DESC""",  # noqa: S608
                (compte_id, jeton_id, jeton_id, compte_id, jeton_id, jeton_id, historique),
            ).fetchall()
            return [_traitement(ligne) for ligne in lignes]

    def chercher_doublon(self, compte_id: str, empreinte: str) -> Traitement | None:
        with self._connexion() as con:
            ligne = con.execute(
                f"""SELECT {_CHAMPS} FROM traitements WHERE compte_id = ? AND empreinte = ?
                    AND etat IN ('en_attente', 'en_cours', 'attend_decision')""",  # noqa: S608
                (compte_id, empreinte),
            ).fetchone()
            return _traitement(ligne) if ligne else None

    def chercher_capture(self, compte_id: str, capture_id: str) -> Traitement | None:
        with self._connexion() as con:
            ligne = con.execute(
                f"""SELECT {_CHAMPS} FROM traitements WHERE compte_id = ? AND capture_id = ?
                    AND etat IN ('en_attente', 'en_cours', 'termine', 'attend_decision')""",  # noqa: S608
                (compte_id, capture_id),
            ).fetchone()
            return _traitement(ligne) if ligne else None

    def prendre(self) -> Traitement | None:
        """Une seule instruction départage une annulation, deux travailleurs et un nouveau dépôt."""
        maintenant = self.horloge()
        with self._connexion() as con:
            ligne = con.execute(
                f"""UPDATE traitements SET etat = 'en_cours', commence = ?, dernier_progres = ?
                    WHERE ordre = (SELECT ordre FROM traitements WHERE etat = 'en_attente'
                                   ORDER BY priorite, ordre LIMIT 1)
                    AND NOT EXISTS (SELECT 1 FROM traitements WHERE etat = 'en_cours')
                    RETURNING {_CHAMPS}""",  # noqa: S608
                (maintenant, maintenant),
            ).fetchone()
            return _traitement(ligne) if ligne else None

    def a_traiter(self) -> bool:
        with self._connexion() as con:
            return con.execute("SELECT 1 FROM traitements WHERE etat = 'en_attente' LIMIT 1").fetchone() is not None

    def cours(self) -> Traitement | None:
        with self._connexion() as con:
            ligne = con.execute(
                f"SELECT {_CHAMPS} FROM traitements WHERE etat = 'en_cours'",  # noqa: S608
            ).fetchone()
            return _traitement(ligne) if ligne else None

    def devant(self, traitement: Traitement) -> int:
        with self._connexion() as con:
            return con.execute(
                """SELECT count(*) FROM traitements WHERE etat = 'en_attente'
                    AND (priorite, ordre) < (?, ?)""",
                (traitement.priorite, traitement.ordre),
            ).fetchone()[0]

    def actualiser(self, traitement: Traitement, suivi: Suivi, *, avance: bool) -> None:
        with self._connexion() as con:
            con.execute(
                """UPDATE traitements SET suivi = ?, dernier_progres = COALESCE(?, dernier_progres)
                    WHERE id = ? AND etat = 'en_cours' AND commence = ?""",
                (suivi.model_dump_json(), self.horloge() if avance else None, traitement.depot.id, traitement.commence),
            )

    def achever(self, traitement: Traitement, etat: Literal["termine", "echec", "bloque", "a_reprendre"],
                suivi: Suivi) -> None:
        with self._connexion() as con:
            con.execute(
                "UPDATE traitements SET etat = ?, suivi = ? WHERE id = ? AND etat = 'en_cours' AND commence = ?",
                (etat, suivi.model_dump_json(), traitement.depot.id, traitement.commence),
            )

    def constater_interruption(self) -> None:
        """Appelé au démarrage par le seul superviseur, avant d'autoriser les prises."""
        with self._connexion() as con:
            con.execute("UPDATE traitements SET etat = 'a_reprendre' WHERE etat = 'en_cours'")

    def annuler(self, traitement: Traitement) -> bool:
        with self._connexion() as con:
            return con.execute(
                "UPDATE traitements SET etat = 'annule' WHERE id = ? AND etat = 'en_attente'",
                (traitement.depot.id,),
            ).rowcount == 1

    def abandonner(self, traitement: Traitement) -> bool:
        with self._connexion() as con:
            return con.execute(
                "UPDATE traitements SET etat = 'annule' WHERE id = ? AND etat IN ('a_reprendre', 'attend_decision')",
                (traitement.depot.id,),
            ).rowcount == 1

    def confirmer(self, traitement: Traitement) -> bool:
        with self._connexion() as con:
            return con.execute(
                "UPDATE traitements SET etat = 'en_attente' WHERE id = ? AND etat = 'attend_decision'",
                (traitement.depot.id,),
            ).rowcount == 1

    def relancer(self, traitement: Traitement) -> bool:
        suivi = traitement.suivi.model_copy(update={"erreur": None, "erreur_code": None, "erreur_params": {}})
        with self._connexion() as con:
            return con.execute(
                """UPDATE traitements SET etat = 'en_attente', priorite = 0, commence = NULL,
                          dernier_progres = NULL, suivi = ? WHERE id = ? AND etat = ?
                          AND etat IN ('a_reprendre', 'annule', 'bloque', 'echec')""",
                (suivi.model_dump_json(), traitement.depot.id, traitement.etat),
            ).rowcount == 1

    def retirer_annule(self, traitement: Traitement, nettoyer: Callable[[], None]) -> bool:
        with self._connexion() as con:
            retire = con.execute(
                "DELETE FROM traitements WHERE id = ? AND etat = 'annule'",
                (traitement.depot.id,),
            ).rowcount == 1
            if retire:
                nettoyer()
            return retire
