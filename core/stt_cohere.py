"""Cohere Transcribe 2 local et repli sur Whisper pour la garde de langue."""

from __future__ import annotations

import wave
from collections.abc import Iterable
from pathlib import Path
from typing import Optional, TypedDict

import numpy as np

from . import langue_parole, messages, stt
from .config import (
    COHERE_STT_MODEL,
    COHERE_STT_REVISION,
    COHERE_STT_TAILLE_MO,
    WHISPER_DETECTION_MODEL,
    WHISPER_DETECTION_REVISION,
    WHISPER_DETECTION_TAILLE_MO,
    WHISPER_MODEL,
)
from .stt_base import PartialCb, Progress, Segment, Transcript


class MotDate(TypedDict):
    word: str
    start: float
    end: float


def phrases_depuis_mots(mots: Iterable[MotDate], langue: str) -> list[Segment]:
    """Regroupe les mots datés, indépendamment des blocs rendus par Cohere."""
    segments: list[Segment] = []
    textes: list[str] = []
    debut = fin = 0.0
    separateur = "" if langue in ("zh", "ja") else " "
    for mot in mots:
        texte = mot["word"].strip()
        if not texte:
            continue
        debut_mot, fin_mot = mot["start"], mot["end"]
        if textes and (
            debut_mot > fin + 0.5 or textes[-1].rstrip("\"'’”»）)]").endswith((".", "?", "!", "。", "？", "！"))
        ):
            segments.append(Segment(start=debut, end=fin, text=separateur.join(textes)))
            textes.clear()
        if not textes:
            debut, fin = debut_mot, fin_mot
        textes.append(texte)
        fin = max(fin, fin_mot)
    if textes:
        segments.append(Segment(start=debut, end=fin, text=separateur.join(textes)))
    return segments


# Seuls les poids sont partagés. Chaque événement de progression et moteur servi
# reste attaché à l'instance par travail créée par le registre.
_poids = None
_FICHIERS_MODELE = ("config.json", "model.safetensors", "processor_config.json", "tokenizer.json")
_FICHIERS_BASE = ("config.json", "weights.npz")


def retirer_poids() -> bool:
    global _poids
    charge = _poids is not None
    _poids = None
    return charge


def _snapshot_en_cache(repo: str, revision: str, fichiers: tuple[str, ...]) -> Optional[Path]:
    try:
        from huggingface_hub import snapshot_download
        from huggingface_hub.errors import LocalEntryNotFoundError
    except ImportError:
        return None
    try:
        dossier = Path(snapshot_download(
            repo, revision=revision, local_files_only=True,
        ))
    except (LocalEntryNotFoundError, OSError):
        return None
    return dossier if all((dossier / nom).is_file() for nom in fichiers) else None


def _dossier_en_cache() -> Optional[Path]:
    return _snapshot_en_cache(COHERE_STT_MODEL, COHERE_STT_REVISION, _FICHIERS_MODELE)


def _telecharger_modele() -> Path:
    from huggingface_hub import snapshot_download

    return Path(snapshot_download(
        COHERE_STT_MODEL, revision=COHERE_STT_REVISION, token=False,
        allow_patterns=_FICHIERS_MODELE,
    ))


def _charger_cohere(progress: Optional[Progress]):
    global _poids
    if _poids is not None:
        return _poids
    try:
        from mlx_audio.stt.utils import load

        dossier = _dossier_en_cache()
    except Exception:  # noqa: BLE001 — un cache ou une installation illisible déclenche le repli
        return None
    if dossier is None:
        if progress:
            progress(0.06, messages.telechargement_cohere(COHERE_STT_TAILLE_MO))
        try:
            dossier = _telecharger_modele()
        except Exception:  # noqa: BLE001 — le travail continue avec Whisper si le serveur est indisponible
            return None
    if progress:
        progress(0.09, messages.chargement_modele("Cohere"))
    try:
        _poids = load(dossier, strict=True)
    except Exception:  # noqa: BLE001 — un modèle incompatible peut être présent sur le disque
        return None
    return _poids


def _parole_avant_transcription(wav_path: Path) -> list[langue_parole.ZoneParole]:
    """Lit le préfixe pour la graine, puis les zones par accès direct."""
    sr = langue_parole.SAMPLE_RATE

    def lire(wav: wave.Wave_read, taille: int) -> bytes:
        pcm = wav.readframes(taille)
        if len(pcm) != 2 * taille:
            raise EOFError("WAV PCM tronqué.")
        return pcm

    with wave.open(str(wav_path), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (sr, 1, 2):
            raise ValueError("La détection Cohere attend un WAV PCM mono 16 kHz.")
        total = wav.getnframes()
        prefixe = b""
        if total >= 3 * langue_parole.ZONE_COHERE_S * sr:
            prefixe = lire(wav, int(langue_parole.PAROLE_MAX_S * sr))
        zones = []
        for debut, taille in langue_parole.bornes_zones_cohere(prefixe, total):
            wav.setpos(debut)
            audio = np.frombuffer(lire(wav, taille), dtype="<i2").astype(np.float32) / 32768.0
            zones.append(langue_parole.ZoneParole(debut, langue_parole.parole_de_zone(audio)))
        return zones


def _dossier_detecteur_base(progress: Optional[Progress]) -> Optional[Path]:
    dossier = _snapshot_en_cache(WHISPER_DETECTION_MODEL, WHISPER_DETECTION_REVISION, _FICHIERS_BASE)
    if dossier is not None:
        return dossier
    if progress:
        progress(0.02, messages.telechargement_detecteur_langue(WHISPER_DETECTION_TAILLE_MO))
    try:
        from huggingface_hub import snapshot_download

        return Path(snapshot_download(
            WHISPER_DETECTION_MODEL, revision=WHISPER_DETECTION_REVISION, token=False,
            allow_patterns=_FICHIERS_BASE,
        ))
    except Exception:  # noqa: BLE001 — Base peut être indisponible au premier usage
        return None


class CohereEngine:
    name = "cohere"
    model_name = COHERE_STT_MODEL
    garde_langue = True

    def __init__(self, language: Optional[str] = None) -> None:
        self.language = language

    def transcribe(
        self,
        wav_path: Path,
        *,
        progress: Optional[Progress] = None,
        on_partial: Optional[PartialCb] = None,
        langue_secours: Optional[str] = None,
    ) -> Transcript:
        self.name = "cohere"
        modele_detection = None

        def construire_detecteur(turbo: bool) -> Optional[langue_parole.DetecteurLangue]:
            from .stt_whisper import WhisperEngine, _modele_en_cache

            nonlocal modele_detection
            if retirer_poids():
                stt.vider_memoire_mlx()
            stt.liberer_whisper()
            if turbo:
                modele_detection = WHISPER_MODEL
                if progress:
                    progress(0.03, messages.seconde_ecoute_langue())
                    if not _modele_en_cache(WHISPER_MODEL):
                        progress(0.035, messages.telechargement_modele("Whisper"))
                return WhisperEngine(model_name=WHISPER_MODEL)._detecter
            dossier = _dossier_detecteur_base(progress)
            if dossier is None:
                return None
            modele_detection = WHISPER_DETECTION_MODEL
            detecteur = WhisperEngine(model_name=modele_detection)
            detecteur._source = str(dossier)
            return detecteur._detecter

        if self.language:
            decision = langue_parole.DecisionLangue(self.language, langue_parole.DEMANDEE)
        else:
            try:
                zones = _parole_avant_transcription(wav_path)
            except (wave.Error, EOFError, OSError, ValueError):
                decision = langue_parole.DecisionLangue(None, langue_parole.WHISPER, raison="detection_wav_unreadable")
            else:
                trois_passages = len(zones) == 3
                if progress:
                    progress(0.01, messages.ecoute_enregistrement(trois_passages))
                decision = langue_parole.decider_langue_cohere(zones, langue_secours, construire_detecteur)
                if progress:
                    if decision.raison == "insufficient_speech":
                        progress(0.04, messages.parole_insuffisante(decision.langue))
                    elif decision.raison == "account_low_confidence":
                        progress(0.05, messages.langue_compte_cohere(decision.langue))
                    elif decision.source == langue_parole.PAROLE:
                        progress(0.05, messages.langue_reconnue_cohere(decision.langue, trois_passages))

        choix = decision.provenance()
        if modele_detection:
            choix["detection_model"] = modele_detection
        if modele_detection == WHISPER_DETECTION_MODEL:
            choix["detection_revision"] = WHISPER_DETECTION_REVISION
        langue = langue_parole.langue_pour_cohere(decision)
        modele = None
        if langue:
            stt.liberer_whisper()
            modele = _charger_cohere(progress)
        if modele is None:
            from .stt_whisper import WhisperEngine

            if retirer_poids():
                stt.vider_memoire_mlx()
            self.name = "whisper"
            if langue:
                raison = "cohere_unavailable"
                if progress:
                    progress(0.10, messages.transcription_repli_cohere())
            elif decision.raison in ("detection_wav_unreadable", "insufficient_speech"):
                raison = decision.raison
            elif not decision.langue or decision.source == langue_parole.NON_CONFIRMEE:
                raison = "language_unconfirmed"
            else:
                raison = "unsupported_language"
                if progress:
                    progress(0.10, messages.transcription_langue_hors_cohere())

            # Une décision déjà confirmée (ou demandée) évite un second calcul.
            langue_whisper = decision.langue if decision.source in (
                langue_parole.DEMANDEE, langue_parole.PAROLE, langue_parole.COMPTE,
            ) else None

            def progression_whisper(fraction, message):
                if progress:
                    progress(0.10 + 0.90 * fraction, message)

            transcript = WhisperEngine(language=langue_whisper).transcribe(
                wav_path, progress=progression_whisper if progress else None,
                on_partial=on_partial, langue_secours=langue_secours,
            )
            transcript.model_servi = WHISPER_MODEL
            choix_final = choix if langue_whisper else (transcript.decision_langue or {})
            transcript.decision_langue = {**choix_final, "fallback_reason": raison}
            if not langue_whisper:
                transcript.decision_langue["cohere_attempt"] = choix
            return transcript

        if progress:
            progress(0.12, messages.transcription("Cohere"))
        resultat = modele.generate(
            wav_path, language=langue, sample_rate=langue_parole.SAMPLE_RATE, word_timestamps=True,
        )
        segments = phrases_depuis_mots((mot for bloc in resultat.segments for mot in bloc["words"]), langue)
        if on_partial and segments:
            on_partial(segments)
        if progress:
            progress(1.0, messages.transcription_terminee())
        separateur = "" if langue in ("zh", "ja") else " "
        return Transcript(
            segments=segments,
            full_text=separateur.join(segment.text for segment in segments),
            language=langue,
            model_servi=f"{COHERE_STT_MODEL}@{COHERE_STT_REVISION}",
            decision_langue=choix,
        )
