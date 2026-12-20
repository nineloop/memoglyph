"""Les erreurs typées de la chaîne de compte rendu.

Le module ne quitte jamais le programme : il lève l'une de ces exceptions. Chacune porte :
  code          identifiant stable, pour la file journalisée et la traduction de l'interface ;
  sortie        code de retour de la ligne de commande (1 : rien n'est écrit ; 2 : réponse reçue mais inutilisable) ;
  message       phrase en français, lisible telle quelle ;
  details       ce qui aide à diagnostiquer (chemin, statut HTTP, nombre d'essais…). Jamais de clé.

`SortieTronquee` et `SortieInvalide` portent en mémoire la réponse brute (`texte`) et la mesure (`mesure`).
`ecrire_echec` ne persiste que le code et les compteurs sûrs.

`core/erreurs.py` traduit `TranscriptNonCitable` par `step.error.notCitable`.
"""
from __future__ import annotations

from typing import Any, Optional


class ErreurChaine(Exception):
    code = "cr.erreur"
    sortie = 1

    def __init__(self, message: str, **details: Any):
        super().__init__(message)
        self.message = message
        self.details = details

    def __str__(self) -> str:
        return self.message


# ── Entrées ──────────────────────────────────────────────────────────────────────────────────────

class FichierIntrouvable(ErreurChaine):
    code = "cr.fichier.introuvable"


class GabaritInvalide(ErreurChaine):
    code = "cr.gabarit.invalide"


class ProjetInvalide(ErreurChaine):
    code = "cr.projet.invalide"


class TranscriptNonCitable(ErreurChaine):
    """Aucune ligne [hh:mm:ss] : rien ne peut être cité, on n'appelle pas le modèle."""
    code = "cr.transcription.sans_horodatage"


class ContexteDepasse(ErreurChaine):
    """Même l’invite compacte dépasse le contexte disponible pour le compte rendu."""

    code = "cr.contexte.depasse"


# ── Réglages ─────────────────────────────────────────────────────────────────────────────────────

class ModeleInconnu(ErreurChaine):
    code = "cr.modele.inconnu"


class CleAbsente(ErreurChaine):
    code = "cr.cle.absente"


class EffortNonPermis(ErreurChaine):
    code = "cr.effort.non_permis"


# ── Serveur et fournisseur ───────────────────────────────────────────────────────────────────────

class RequeteRefusee(ErreurChaine):
    """Le fournisseur a répondu par une erreur HTTP qui n'est pas une coupure du moteur. Pas de nouvel essai."""
    code = "cr.fournisseur.refus"


class QuotaAtteint(RequeteRefusee):
    """HTTP 429 : attendre puis relancer, sans nouvel essai automatique."""

    code = "cr.fournisseur.quota"


class ServeurInjoignable(ErreurChaine):
    """Connexion impossible ou coupée, et le serveur ne répond plus au contrôle qui suit."""
    code = "cr.serveur.injoignable"


class ModeleNonCharge(ErreurChaine):
    """Le serveur répond, mais le modèle n'y est plus chargé (moteur tué puis service relancé à vide)."""
    code = "cr.serveur.modele_non_charge"


class MoteurInterrompu(ErreurChaine):
    """Coupure en cours d'appel, nouvel essai fait une fois, et il a échoué aussi."""
    code = "cr.serveur.moteur_interrompu"


class DelaiDepasse(ErreurChaine):
    """Aucune réponse dans le délai. Pas de nouvel essai : il coûterait le même délai."""
    code = "cr.serveur.delai"


# ── Réponse ──────────────────────────────────────────────────────────────────────────────────────

class _ReponseInutilisable(ErreurChaine):
    sortie = 2

    def __init__(self, message: str, texte: str = "", mesure: Optional[dict] = None, **details: Any):
        super().__init__(message, **details)
        self.texte = texte
        self.mesure = mesure or {}


class SortieTronquee(_ReponseInutilisable):
    """Plafond de jetons atteint avant la fin du JSON. Pas de nouvel essai : il faut changer un réglage
    (plafond, réflexion), pas répéter le même appel."""
    code = "cr.sortie.tronquee"


class SortieInvalide(_ReponseInutilisable):
    """JSON complet mais hors du contrat (champ manquant ou en trop, heure mal formée…)."""
    code = "cr.sortie.invalide"


TOUTES: tuple[type[ErreurChaine], ...] = (
    FichierIntrouvable, GabaritInvalide, ProjetInvalide, TranscriptNonCitable, ContexteDepasse,
    ModeleInconnu, CleAbsente, EffortNonPermis,
    RequeteRefusee, QuotaAtteint, ServeurInjoignable, ModeleNonCharge, MoteurInterrompu, DelaiDepasse,
    SortieTronquee, SortieInvalide,
)
