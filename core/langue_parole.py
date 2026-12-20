"""Garde sur la langue : la détecter sur de la PAROLE, pas sur les 30 premières secondes brutes.

En détection automatique, `mlx_whisper` lisait la langue sur les 30 premières secondes du
fichier, puis la gardait pour toute la réunion. Un début de silence, de musique ou de bruit de
salle laissait alors peu de parole dans cette fenêtre, et Whisper répondait « en » presque
toujours, même devant une réunion française. Ce qui décide, c'est la QUANTITÉ de parole dans la
fenêtre, pas la probabilité affichée : sur une vraie ouverture bruitée, Whisper affirme « en » à
près de 0,9.

Ce module repère la parole (numpy seul, aucune dépendance nouvelle), en extrait jusqu'à 30 s et
décide de la langue dans cet ordre :

1. la langue demandée (écran ou API), prise telle quelle ;
2. la langue détectée sur au moins 15 s de parole, si la plus probable dépasse 0,5 ;
3. la langue retenue dans le compte, si Whisper la connaît ;
4. à défaut, la langue détectée sur le peu de parole trouvé, dite « non confirmée » ; et sans
   aucune parole, la détection de Whisper lui-même, comme avant.

La transcription et ses horodatages ne changent pas : le silence n'est retiré que pour détecter.

Le repérage de la parole : une trame de 30 ms compte comme parole si elle est VOISÉE (pic
d'autocorrélation, dans la bande 70 à 1000 Hz, à une période de voix de 70 à 400 Hz, au-dessus de
0,6) et si son énergie dépasse le plancher du fichier (10e centile) de 6 dB. Le voisement écarte
le silence, le bruit blanc ou rose et un ronflement secteur, qu'un seuil d'énergie seul prenait
pour de la parole. Les trous de moins de 0,5 s sont soudés (consonnes sourdes, respirations), et
seuls les passages d'au moins 0,3 s comptent. Valeurs fixées avant toute mesure.
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

import numpy as np

SAMPLE_RATE = 16000
TRAME_S = 0.03
PLAGE_S = 600.0                 # la parole se cherche dans les 10 premières minutes au plus
BANDE_HZ = (70.0, 1000.0)       # bande de l'autocorrélation
VOIX_HZ = (70.0, 400.0)         # fréquences fondamentales de voix admises
SEUIL_VOISEMENT = 0.6
CENTILE_PLANCHER = 10
MARGE_ENERGIE_DB = 6.0
TROU_MAX_S = 0.5
PASSAGE_MIN_S = 0.3
PAROLE_MAX_S = 30.0             # au plus 30 s de parole pour détecter
PAROLE_MIN_S = 15.0             # en dessous, la détection n'est pas confirmée
PROBA_MIN = 0.5
PROBA_GARDE_COMPTE = 0.8
PROBA_REDETECTION_COHERE = 0.8
ZONE_COHERE_S = 120

# Les façons dont la langue a été décidée (écrites dans la provenance du transcript).
DEMANDEE = "requested"
PAROLE = "speech"
COMPTE = "account"
NON_CONFIRMEE = "speech_unconfirmed"
WHISPER = "whisper_default"

# Codes acceptés par Cohere Transcribe 2 en mode langue imposée.
LANGUES_COHERE = frozenset({"ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh"})

DetecteurLangue = Callable[[np.ndarray], dict[str, float]]


@dataclass(frozen=True)
class ZoneParole:
    debut: int  # échantillons, avant retrait des silences
    parole: np.ndarray


@dataclass(frozen=True)
class ZoneDetectee:
    debut: int
    taille_parole: int
    langue: Optional[str]
    probabilite: Optional[float]

    def provenance(self) -> dict:
        return {
            "start_seconds": round(self.debut / SAMPLE_RATE, 3),
            "speech_seconds": round(self.taille_parole / SAMPLE_RATE, 1),
            "detected_language": self.langue,
            "probability": None if self.probabilite is None else round(self.probabilite, 3),
        }


@dataclass(frozen=True)
class DecisionLangue:
    """La langue décidée (None : laisser Whisper détecter) et comment."""

    langue: Optional[str]
    source: str
    parole_s: float = 0.0
    probabilite: Optional[float] = None
    langue_detectee: Optional[str] = None
    raison: Optional[str] = None
    zones: tuple[ZoneDetectee, ...] = ()

    def provenance(self) -> dict:
        """Pour l'empreinte scellée du transcript, aux clés anglaises comme ses voisines."""
        resultat = {"language": self.langue, "source": self.source,
                    "speech_seconds": round(self.parole_s, 1),
                    "probability": None if self.probabilite is None else round(self.probabilite, 3)}
        if self.raison:
            resultat["reason"] = self.raison
        if self.langue_detectee:
            resultat["detected_language"] = self.langue_detectee
        if self.zones:
            resultat["detection_zones"] = [zone.provenance() for zone in self.zones]
        return resultat


def langue_pour_cohere(decision: DecisionLangue) -> Optional[str]:
    """Une demande, une détection confirmée ou la langue du compte en dernier recours."""
    if decision.source in (DEMANDEE, PAROLE, COMPTE):
        return langue_connue(decision.langue, LANGUES_COHERE)
    return None


def _trames(audio: np.ndarray) -> np.ndarray:
    n = int(TRAME_S * SAMPLE_RATE)
    k = len(audio) // n
    x = np.asarray(audio[: k * n], dtype=np.float64).reshape(k, n)
    return x - x.mean(axis=1, keepdims=True)


def voisement(audio: np.ndarray) -> np.ndarray:
    """Par trame : le pic d'autocorrélation normalisée à une période de voix, dans la bande
    70 à 1000 Hz ; 0 quand le maximum tombe au bord de la plage (bruit lisse, pas une période)."""
    x = _trames(audio)
    if len(x) == 0:
        return np.zeros(0)
    n = x.shape[1]
    spectre = np.abs(np.fft.rfft(x, 2 * n, axis=1)) ** 2
    freqs = np.fft.rfftfreq(2 * n, 1 / SAMPLE_RATE)
    spectre[:, (freqs < BANDE_HZ[0]) | (freqs > BANDE_HZ[1])] = 0.0
    ac = np.fft.irfft(spectre, axis=1)[:, :n]
    r0 = np.maximum(ac[:, 0], 1e-12)
    lo, hi = int(SAMPLE_RATE / VOIX_HZ[1]), int(SAMPLE_RATE / VOIX_HZ[0])
    zone = ac[:, lo: hi + 1]
    rang = zone.argmax(axis=1)
    pic = zone[np.arange(len(zone)), rang] / r0
    pic[(rang == 0) | (rang == zone.shape[1] - 1)] = 0.0
    return pic


def _energie_db(audio: np.ndarray) -> np.ndarray:
    x = _trames(audio)
    return 20 * np.log10(np.maximum(np.sqrt((x ** 2).mean(axis=1)), 1e-5))


def _plages(masque: np.ndarray) -> list[tuple[int, int]]:
    plages, i, n = [], 0, len(masque)
    while i < n:
        j = i
        while j < n and masque[j] == masque[i]:
            j += 1
        if masque[i]:
            plages.append((i, j))
        i = j
    return plages


def _trames_voisees(audio: np.ndarray) -> np.ndarray:
    energie = _energie_db(audio)
    if len(energie) == 0:
        return np.empty(0, dtype=bool)
    return (voisement(audio) > SEUIL_VOISEMENT) & (
        energie > np.percentile(energie, CENTILE_PLANCHER) + MARGE_ENERGIE_DB)


def _souder_trames(masque: np.ndarray) -> list[tuple[int, int]]:
    plages = _plages(masque)
    for (_, fin), (debut, _) in zip(plages, plages[1:]):
        if (debut - fin) * TRAME_S < TROU_MAX_S:
            masque[fin:debut] = True
    return _plages(masque)


def passages_de_parole(audio: np.ndarray) -> list[tuple[float, float]]:
    """Les passages de parole (début, fin en secondes) dans les 10 premières minutes."""
    audio = np.asarray(audio)[: int(PLAGE_S * SAMPLE_RATE)]
    return [(a * TRAME_S, b * TRAME_S) for a, b in _souder_trames(_trames_voisees(audio))
            if (b - a) * TRAME_S >= PASSAGE_MIN_S]


def extrait_de_parole(audio: np.ndarray, passages: Iterable[tuple[float, float]],
                      mode: str = "concat") -> np.ndarray:
    """Jusqu'à 30 s de parole. `concat` : les passages mis bout à bout, sans les pauses ;
    `fenetre` : 30 s d'un seul tenant à partir de la première parole (pauses comprises)."""
    audio = np.asarray(audio)
    passages = list(passages)
    if not passages:
        return audio[:0]
    if mode == "fenetre":
        debut = int(passages[0][0] * SAMPLE_RATE)
        return audio[debut: debut + int(PAROLE_MAX_S * SAMPLE_RATE)]
    morceaux, reste = [], int(PAROLE_MAX_S * SAMPLE_RATE)
    for debut, fin in passages:
        a, b = int(debut * SAMPLE_RATE), int(fin * SAMPLE_RATE)
        morceau = audio[a: min(b, a + reste)]
        morceaux.append(morceau)
        reste -= len(morceau)
        if reste <= 0:
            break
    return np.concatenate(morceaux)


def langue_connue(code: Optional[str], connues: Iterable[str]) -> Optional[str]:
    """Le code s'il est une langue que Whisper connaît, sinon None (vide, « auto », texte libre)."""
    code = str(code or "").strip().lower()
    return code if code and code in set(connues) else None


def decider_langue(
    audio: np.ndarray,
    *,
    demandee: Optional[str],
    secours: Optional[str],
    detecter: Callable[[np.ndarray], dict[str, float]],
    connues: Iterable[str],
    mode: str = "concat",
) -> DecisionLangue:
    """Garde du chemin Whisper, sur les passages des dix premières minutes."""
    if demandee:
        return DecisionLangue(demandee, DEMANDEE)
    passages = passages_de_parole(audio)
    extrait = extrait_de_parole(audio, passages, mode)
    parole_s = len(extrait) / SAMPLE_RATE
    langue = proba = None
    if parole_s > 0:
        probas = detecter(extrait)
        if probas:
            langue = max(probas, key=probas.get)
            proba = float(probas[langue])
            if parole_s >= PAROLE_MIN_S and proba > PROBA_MIN:
                return DecisionLangue(langue, PAROLE, parole_s, proba)
    du_compte = langue_connue(secours, connues)
    if du_compte:
        return DecisionLangue(du_compte, COMPTE, parole_s, proba)
    if langue:
        return DecisionLangue(langue, NON_CONFIRMEE, parole_s, proba)
    return DecisionLangue(None, WHISPER, parole_s)


def bornes_zones_cohere(prefixe_pcm: bytes, echantillons: int) -> list[tuple[int, int]]:
    """Début et longueur en échantillons des zones disjointes à lire."""
    taille = ZONE_COHERE_S * SAMPLE_RATE
    if echantillons < 3 * taille:
        return [(0, echantillons)]
    empreinte = hashlib.sha256(prefixe_pcm + echantillons.to_bytes(8, "little")).digest()
    tirage = random.Random(empreinte)
    return [
        (tirage.randint(i * echantillons // 3, (i + 1) * echantillons // 3 - taille), taille)
        for i in range(3)
    ]


def parole_de_zone(audio: np.ndarray) -> np.ndarray:
    """Retire les silences avec un plancher d'énergie calculé sur la zone entière."""
    taille_trame = int(TRAME_S * SAMPLE_RATE)
    passages = [audio[a * taille_trame:b * taille_trame]
                for a, b in _souder_trames(_trames_voisees(audio))
                if (b - a) * TRAME_S >= PASSAGE_MIN_S]
    return np.concatenate(passages) if passages else audio[:0].copy()


def _langue_probable(probas: dict[str, float]) -> tuple[Optional[str], Optional[float]]:
    if not probas:
        return None, None
    langue = max(sorted(probas), key=probas.get)
    return langue, float(probas[langue])


def _detecter_zones(
    zones: list[ZoneParole], detecter: Optional[DetecteurLangue],
) -> tuple[Optional[str], Optional[float], tuple[ZoneDetectee, ...]]:
    taille = int(PAROLE_MAX_S * SAMPLE_RATE)
    parole_totale = sum(len(zone.parole) for zone in zones)
    globales: dict[str, float] = {}
    mesures = []
    for zone in zones:
        parole = len(zone.parole)
        probas: dict[str, float] = {}
        if detecter is not None:
            for i in range(0, parole, taille):
                fenetre = zone.parole[i:i + taille]
                for code, proba in detecter(fenetre).items():
                    probas[code] = probas.get(code, 0.0) + proba * len(fenetre)
        for code, somme in probas.items():
            globales[code] = globales.get(code, 0.0) + somme
        moyennes = {code: somme / parole for code, somme in probas.items()}
        mesures.append(ZoneDetectee(zone.debut, parole, *_langue_probable(moyennes)))
    globales = {code: somme / parole_totale for code, somme in globales.items()}
    return (*_langue_probable(globales), tuple(mesures))


def decider_langue_cohere(
    zones: list[ZoneParole],
    secours: Optional[str],
    construire_detecteur: Callable[[bool], Optional[DetecteurLangue]],
) -> DecisionLangue:
    """Détecte avec base puis, si les scores le demandent, avec turbo."""
    parole_s = sum(len(zone.parole) for zone in zones) / SAMPLE_RATE
    du_compte = langue_connue(secours, LANGUES_COHERE)
    if parole_s < PAROLE_MIN_S:
        _, _, mesures = _detecter_zones(zones, None)
        return DecisionLangue(du_compte, COMPTE if du_compte else WHISPER, parole_s,
                              raison="insufficient_speech", zones=mesures)

    langue, proba, mesures = _detecter_zones(zones, construire_detecteur(False))
    langues = {zone.langue for zone in mesures if zone.langue is not None}
    if proba is None or proba < PROBA_REDETECTION_COHERE or len(langues) > 1 or langue not in LANGUES_COHERE:
        langue, proba, mesures = _detecter_zones(zones, construire_detecteur(True))
    if langue is None or proba is None:
        return DecisionLangue(None, WHISPER, parole_s, zones=mesures)
    if du_compte and langue != du_compte and proba < PROBA_GARDE_COMPTE:
        return DecisionLangue(du_compte, COMPTE, parole_s, proba, langue, "account_low_confidence", mesures)
    return DecisionLangue(langue, PAROLE if proba >= PROBA_MIN else NON_CONFIRMEE, parole_s, proba, zones=mesures)
