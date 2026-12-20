"""Validation des gabarits et des projets YAML, construction du schéma et revalidation des réponses."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal, Optional, Union

import yaml
from pydantic import (BaseModel, ConfigDict, Field, StringConstraints, ValidationError,
                      create_model, model_validator)

from .erreurs import FichierIntrouvable, GabaritInvalide, ProjetInvalide, SortieInvalide, SortieTronquee

DOSSIER_GABARITS = Path(__file__).resolve().parent / "gabarits"
HMS_MOTIF = r"^[0-9]{2}:[0-9]{2}:[0-9]{2}$"
HMS = Annotated[str, StringConstraints(pattern=HMS_MOTIF)]
Champ = Literal["texte", "qui", "quoi", "reponse", "horodatage"]   # réponse distincte de la question dans le webinaire
Effort = Literal["none", "low", "medium", "high"]

# Raisons de fin qui signalent un plafond atteint : OpenAI et LM Studio « length », Anthropic « max_tokens »,
# Ollama « length » (done_reason).
FINS_TRONQUEES = frozenset({"length", "max_tokens"})


class Rubrique(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    titre: str
    question: Optional[str] = None
    champs: list[Champ] = Field(min_length=1)

    @model_validator(mode="after")
    def _champs(self):
        if len(set(self.champs)) != len(self.champs):
            raise ValueError(f"rubrique {self.id} : champ en double")
        if "texte" not in self.champs and "quoi" not in self.champs:
            raise ValueError(f"rubrique {self.id} : il faut un champ texte ou quoi")
        return self


class Gabarit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    version: int = Field(ge=1)
    langue: Literal["fr", "en"]
    genre: str
    description: str = ""
    consigne: str = Field(min_length=50)
    resume: bool = True
    rubriques: list[Rubrique] = Field(min_length=1)

    @model_validator(mode="after")
    def _coherence(self):
        ids = [r.id for r in self.rubriques]
        if len(set(ids)) != len(ids):
            raise ValueError("deux rubriques portent le même id")
        if "resume" in ids:
            raise ValueError("« resume » est réservé au résumé")
        avec_q = [r.id for r in self.rubriques if r.question]
        if "{questions}" in self.consigne and len(avec_q) != len(ids):
            raise ValueError("la consigne cite {questions} : chaque rubrique doit porter sa question")
        if avec_q and "{questions}" not in self.consigne:
            raise ValueError("des rubriques ont une question, mais la consigne ne cite pas {questions}")
        return self


class EntreeLexique(BaseModel):
    model_config = ConfigDict(extra="forbid")
    forme: str
    entendu: list[str] = []
    note: Optional[str] = None


class ReglagesModeles(BaseModel):
    """Réglages de modèle d'un projet (point 11.2). Tout est facultatif : ce qui manque prend la valeur
    par défaut de la chaîne (voir `fournisseurs.reglages_effectifs`)."""
    model_config = ConfigDict(extra="forbid")
    defaut: Optional[str] = None                                  # ex. « local:q27 », « haiku »
    max_sortie: Optional[int] = Field(default=None, ge=500, le=64000)
    effort: Optional[Effort] = None


class Projet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    gabarit: str
    langue: Literal["fr", "en"] = "fr"
    lexique: list[EntreeLexique] = []
    modeles: ReglagesModeles = ReglagesModeles()


# ── Chargement ───────────────────────────────────────────────────────────────────────────────────

def trouver_gabarit(nom: Union[str, Path], dossier: Optional[Path] = None) -> Path:
    """Un id (« projet ») se cherche dans le dossier des gabarits ; un chemin .yaml est pris tel quel."""
    p = Path(nom)
    return p if p.suffix in (".yaml", ".yml") else (dossier or DOSSIER_GABARITS) / f"{nom}.yaml"


def _charger(path: Path, modele: type[BaseModel], erreur: type[Exception]):
    if not path.is_file():
        raise FichierIntrouvable(f"{path} : fichier introuvable", chemin=str(path))
    try:
        donnees = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise erreur(f"{path} n'est pas un YAML lisible :\n{e}", chemin=str(path)) from e
    try:
        return modele.model_validate(donnees)
    except ValidationError as e:
        raise erreur(f"{path} n'est pas un {modele.__name__} valide :\n{e}", chemin=str(path),
                     erreurs=e.errors(include_url=False)) from e


def charger_gabarit(nom: Union[str, Path], dossier: Optional[Path] = None) -> Gabarit:
    return _charger(trouver_gabarit(nom, dossier), Gabarit, GabaritInvalide)


def charger_projet(path: Union[str, Path]) -> Projet:
    return _charger(Path(path), Projet, ProjetInvalide)


# ── Du gabarit à la consigne et au schéma ────────────────────────────────────────────────────────

def consigne(g: Gabarit, projet: Optional[Projet] = None) -> str:
    c = g.consigne
    if "{questions}" in c:
        q = "\n".join(f"{i}. [{r.id}] {r.question}" for i, r in enumerate(g.rubriques, 1))
        c = c.replace("{questions}", "\n" + q + "\n")
    if projet and projet.lexique:
        lex = "; ".join(e.forme + (f" (entendu : {', '.join(e.entendu)})" if e.entendu else "")
                        + (f" — {e.note}" if e.note else "") for e in projet.lexique)
        c += f"\nLexique du projet, à écrire sous cette forme : {lex}."
    return c


def schema_json(g: Gabarit, motif: bool = True) -> dict:
    """Schéma imposé au modèle. Construit depuis le gabarit : on n'écrit jamais un schéma à la main."""
    hms = {"type": "string", "pattern": HMS_MOTIF} if motif else {"type": "string"}
    props: dict = {}
    if g.resume:
        props["resume"] = {"type": "string"}
    for r in g.rubriques:
        p = {c: (hms if c == "horodatage" else {"type": "string"}) for c in r.champs}
        props[r.id] = {"type": "array", "items": {"type": "object", "properties": p,
                                                  "required": list(r.champs), "additionalProperties": False}}
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


def modele_sortie(g: Gabarit) -> type[BaseModel]:
    """Le même contrat, côté Python : la réponse du modèle est revalidée ici, quel que soit le fournisseur."""
    champs: dict = {}
    if g.resume:
        champs["resume"] = (str, ...)
    for r in g.rubriques:
        e = {c: (HMS if c == "horodatage" else str, ...) for c in r.champs}
        champs[r.id] = (list[create_model(f"Element_{r.id}", __config__=ConfigDict(extra="forbid"), **e)], ...)
    return create_model("CompteRendu", __config__=ConfigDict(extra="forbid"), **champs)


def revalider(texte: str, g: Gabarit, fin: Optional[str] = None, mesure: Optional[dict] = None) -> dict:
    """JSON du modèle → dict revalidé. Lève `SortieTronquee` si la réponse est inutilisable ET que le plafond
    a été atteint, `SortieInvalide` sinon. Une réponse valide est acceptée même avec `fin: length`."""
    try:
        return modele_sortie(g).model_validate_json(texte).model_dump()
    except ValidationError as e:
        resume = f"{e.error_count()} erreur(s) de validation"
        if fin in FINS_TRONQUEES:
            raise SortieTronquee(
                "le modèle a atteint son plafond de jetons avant la fin du JSON ; augmenter max_sortie "
                "ou réduire la réflexion, puis relancer (pas de nouvel essai automatique)",
                texte=texte, mesure=mesure, fin=fin, erreur=resume) from None
        raise SortieInvalide(f"la réponse du modèle ne respecte pas le contrat du gabarit {g.id} v{g.version} : "
                             f"{resume}", texte=texte, mesure=mesure, fin=fin, erreur=resume) from None
