"""Compte rendu de réunion en un appel de modèle, à partir d'un gabarit YAML.

Le module utilise httpx, Pydantic et PyYAML.
Le module ne quitte jamais le programme : il lève une sous-classe de `ErreurChaine` (voir `erreurs.py`).
"""
from .chaine import (Preparation, Resultat, ecrire_echec, ecrire_sorties, estimer, preparer, preparer_texte, produire,
                     relire)
from .citations import verifier_citations
from .heures import compter_reparations, reparer_heures
from .contrat import (Gabarit, Projet, ReglagesModeles, Rubrique, charger_gabarit, charger_projet, consigne,
                      modele_sortie, revalider, schema_json, trouver_gabarit)
from .erreurs import (CleAbsente, DelaiDepasse, EffortNonPermis, ErreurChaine, FichierIntrouvable,
                      GabaritInvalide, ModeleInconnu, ModeleNonCharge, MoteurInterrompu, ProjetInvalide,
                      QuotaAtteint, RequeteRefusee, ServeurInjoignable, SortieInvalide, SortieTronquee, TranscriptNonCitable)
from .fournisseurs import Reglages, appeler, resoudre, sort_de_la_machine
from .rendu import JETON_APPLICATION, JETON_DEFAUT, en_index, en_markdown
from .transcription import analyser_transcription, lire_transcription

__all__ = [
    "reparer_heures", "compter_reparations",
    "Preparation", "Resultat", "preparer", "preparer_texte", "produire", "relire", "estimer", "ecrire_sorties", "ecrire_echec",
    "verifier_citations", "Gabarit", "Projet", "ReglagesModeles", "Rubrique", "charger_gabarit",
    "charger_projet", "consigne", "modele_sortie", "revalider", "schema_json", "trouver_gabarit",
    "ErreurChaine", "FichierIntrouvable", "GabaritInvalide", "ProjetInvalide", "TranscriptNonCitable",
    "ModeleInconnu", "CleAbsente", "EffortNonPermis", "RequeteRefusee", "QuotaAtteint", "ServeurInjoignable",
    "ModeleNonCharge", "MoteurInterrompu", "DelaiDepasse", "SortieTronquee", "SortieInvalide",
    "Reglages", "appeler", "resoudre", "sort_de_la_machine", "JETON_APPLICATION", "JETON_DEFAUT", "en_index", "en_markdown",
    "analyser_transcription", "lire_transcription",
]
