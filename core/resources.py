"""Arbitrage d'une ressource rare : la mémoire unifiée.

## Le problème

`MAX_ACTIVE_JOBS` ne bornait que deux chemins — transcription et backfill — parce
que seuls ceux-là passent par le gestionnaire de jobs. Le compte-rendu, le RAG et
la réindexation sémantique sont des endpoints **synchrones** : ils échappaient
complètement à la borne.

Une transcription (MLX + pyannote) pouvait donc tourner pendant qu'un CR chargeait
Qwen 9B et qu'une question RAG en demandait un troisième contexte. Sur 18 Go de
RAM unifiée, c'est le scénario que `config.py` décrit depuis le début comme
rendant la machine instable : swap, latences extrêmes, ou échecs Ollama.

## Le choix

Un seul travail lourd à la fois (`MEMOGLYPH_MAX_HEAVY_TASKS`, défaut 1). Sérialiser
n'est pas une limitation regrettable ici : ces tâches sont déjà limitées par le
GPU et la mémoire, les paralléliser ne les accélère pas — ça les fait échouer.

Le garde vit dans `core/` et non dans `api/` : il protège aussi le CLI, les tests
et un futur agent, pas seulement les requêtes HTTP.

## Réentrance

Impérative. `pipeline.run` prend le jeton, puis appelle `profiling` qui interroge
le LLM ; si le profilage reprenait un jeton, on s'auto-bloquerait. Un compteur par
thread rend l'imbrication sans effet — seule l'entrée la plus externe compte.
"""

from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Iterator, Optional

from . import messages
from .config import MAX_HEAVY_TASKS


class ResourcesBusy(RuntimeError):
    """Aucun jeton disponible dans le délai imparti."""


@dataclass(frozen=True)
class _Occupation:
    label: str
    demande: str
    depuis: str


_JOURNAL = logging.getLogger(__name__)
_PLACES = max(1, MAX_HEAVY_TASKS)
_SEM = threading.BoundedSemaphore(_PLACES)
_verrou_occupations = threading.Lock()
_occupations: dict[int, _Occupation] = {}
_local = threading.local()


def _depth() -> int:
    return getattr(_local, "depth", 0)


def labels_des_titulaires() -> tuple[str, ...]:
    """Les libellés des titulaires actuels, du plus ancien au plus récent."""
    with _verrou_occupations:
        return tuple(occupation.label for occupation in _occupations.values())


def _essayer(places: int) -> bool:
    for prise in range(places):
        if not _SEM.acquire(blocking=False):
            for _ in range(prise):
                _SEM.release()
            return False
    return True


@contextmanager
def heavy(*, wait: float = 0.0, label: str = "traitement",
          on_wait: Optional[Callable[[], None]] = None,
          on_acquired: Optional[Callable[[], None]] = None,
          job_id: Optional[str] = None, exclusif: bool = False) -> Iterator[None]:
    """Réserve un créneau de calcul lourd (STT, diarisation, LLM).

    `wait` : secondes d'attente avant d'abandonner. `0` = échoue immédiatement si
    occupé — c'est ce qu'on veut pour une action interactive, où un blocage
    ressemblerait à un plantage. Une tâche de fond, elle, peut attendre.

    Lève `ResourcesBusy` plutôt que de laisser la machine partir en swap : mieux
    vaut un refus explicite qu'une latence de plusieurs minutes inexpliquée.

    `on_wait` : appelé UNE fois, seulement si le créneau est occupé et qu'on accepte d'attendre
    (`wait > 0`), AVANT de bloquer : c'est ce qui rend l'attente visible (« en attente »).
    `on_acquired` : appelé après l'obtention du créneau. Aucun des deux ne l'est en cas de
    réentrance (déjà détenu par ce thread). Sans rappels, le comportement est celui d'avant.
    `job_id` : identifiant du job API, utilisé seulement dans le journal.
    `exclusif` : prise immédiate de tous les jetons. Le travailleur SQLite l'utilise
    pour qu'aucune inférence interactive ne chevauche ses traitements.
    """
    if _depth() > 0:  # déjà détenu par ce thread : imbrication sans effet
        _local.depth += 1
        try:
            yield
        finally:
            _local.depth -= 1
        return

    fil = threading.get_ident()
    places = _PLACES if exclusif else 1
    demande = f"{label} (job {job_id})" if job_id else f"{label} (fil {fil})"

    def prendre() -> _Occupation:
        occupation = _Occupation(label, demande, datetime.now().astimezone().isoformat(timespec="seconds"))
        _occupations[fil] = occupation
        return occupation

    with _verrou_occupations:
        occupation = prendre() if _essayer(places) else None
        titulaires = tuple(_occupations.values()) if occupation is None else ()

    if occupation is None and wait > 0 and not exclusif:
        limite = time.monotonic() + wait
        if on_wait is not None:
            on_wait()
        _JOURNAL.info("attente du créneau par %s (délai %g s) · titulaire : %s", demande, wait,
                      ", ".join(f"{o.demande} depuis {o.depuis}" for o in titulaires) or "en cours d'attribution")
        reste = limite - time.monotonic()
        if reste > 0 and _SEM.acquire(timeout=reste):
            with _verrou_occupations:
                occupation = prendre()
        if occupation is None:
            _JOURNAL.warning("délai du créneau dépassé pour %s (%g s)", demande, wait)

    if occupation is None:
        # Le code porte la cause jusqu'à l'interface (`job.error_code`) ; le texte reste celui d'avant.
        raise ResourcesBusy(messages.trop_d_attente(label))
    _local.depth = 1
    try:
        _JOURNAL.info("créneau pris par %s depuis %s", demande, occupation.depuis)
        if on_acquired is not None:
            on_acquired()
        yield
    finally:
        _local.depth = 0
        with _verrou_occupations:
            del _occupations[fil]
            for _ in range(places):
                _SEM.release()
        _JOURNAL.info("créneau libéré par %s (pris depuis %s)", demande, occupation.depuis)


def busy() -> bool:
    """Un travail lourd est-il en cours ? (indicatif, sans réservation)"""
    if _SEM.acquire(blocking=False):
        _SEM.release()
        return False
    return True
