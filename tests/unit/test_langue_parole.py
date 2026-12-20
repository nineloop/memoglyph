"""Garde sur la langue (`core/langue_parole.py`) : la parole repérée sans modèle, puis la décision.

En détection automatique, Whisper lisait la langue sur les 30 premières secondes brutes : un début
de silence ou de bruit le faisait répondre « en » devant une réunion française. Les signaux sont
construits ici (numpy, graine fixe) ; la détection de langue est un faux, pour tester la chaîne.
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

import numpy as np
import pytest

from core import langue_parole as lp
from core import stt_whisper

pytestmark = pytest.mark.unit

SR = lp.SAMPLE_RATE


def _parole(secondes: float, *, continue_: bool = False, graine: int = 0) -> np.ndarray:
    """Une voix construite : harmoniques d'une fondamentale qui varie, enveloppe syllabique ;
    des pauses de 0,3 à 0,8 s toutes les 2 à 4 s, sauf `continue_` (aucun silence)."""
    rng = np.random.default_rng(graine)
    t = np.arange(int(secondes * SR)) / SR
    f0 = 120 + 20 * np.sin(2 * np.pi * 0.3 * t)
    phase = np.cumsum(f0) / SR
    porteuse = sum(np.sin(2 * np.pi * k * phase) / k for k in range(1, 15))
    porteuse = porteuse + 0.3 * rng.standard_normal(len(t))
    syllabes = np.abs(np.sin(2 * np.pi * 2.0 * t))
    volume = np.repeat(rng.uniform(0.3, 1.0, int(secondes * 4) + 1), SR // 4)[: len(t)]
    if continue_:
        enveloppe = 0.35 + 0.65 * syllabes
    else:
        enveloppe = syllabes ** 1.5
        p = 0.0
        while p < secondes:
            p += rng.uniform(2, 4)
            q = p + rng.uniform(0.3, 0.8)
            enveloppe[int(p * SR): int(q * SR)] = 0.0
            p = q
    return (0.2 * porteuse * enveloppe * volume).astype(np.float32)


def _bruit_brun(secondes: float) -> np.ndarray:
    rng = np.random.default_rng(1)
    x = np.cumsum(rng.standard_normal(int(secondes * SR)))
    x = x - np.convolve(x, np.ones(800) / 800, mode="same")     # sans la dérive très basse
    return (0.01 * x).astype(np.float32)


def _total(passages) -> float:
    return sum(fin - debut for debut, fin in passages)


def test_la_parole_est_trouvee_apres_un_silence_de_debut() -> None:
    passages = lp.passages_de_parole(np.concatenate([np.zeros(25 * SR, np.float32), _parole(30)]))
    assert passages and passages[0][0] >= 25.0
    assert _total(passages) >= lp.PAROLE_MIN_S


@pytest.mark.parametrize("nom,signal", [
    ("silence", np.zeros(60 * SR, np.float32)),
    ("bruit blanc", (0.01 * np.random.default_rng(2).standard_normal(60 * SR)).astype(np.float32)),
    ("bruit brun", _bruit_brun(60)),
    ("ronflement secteur", (0.01 * np.sin(2 * np.pi * 50 * np.arange(60 * SR) / SR)
                            + 0.003 * np.random.default_rng(3).standard_normal(60 * SR)).astype(np.float32)),
])
def test_ni_le_silence_ni_le_bruit_ne_comptent_comme_parole(nom, signal) -> None:
    assert lp.passages_de_parole(signal) == [], nom


def test_une_parole_continue_sans_aucun_silence_donne_assez_de_parole() -> None:
    """Le plancher d'énergie (10e centile) tombe alors sur la parole elle-même : il en faut quand
    même au moins 15 s sur 30."""
    assert _total(lp.passages_de_parole(_parole(30, continue_=True))) >= lp.PAROLE_MIN_S


def test_l_extrait_garde_au_plus_30_s_de_parole_sans_les_pauses() -> None:
    audio = np.concatenate([np.zeros(20 * SR, np.float32), _parole(90)])
    passages = lp.passages_de_parole(audio)
    concat = lp.extrait_de_parole(audio, passages)
    assert len(concat) == int(lp.PAROLE_MAX_S * SR)
    fenetre = lp.extrait_de_parole(audio, passages, mode="fenetre")
    assert len(fenetre) == int(lp.PAROLE_MAX_S * SR)
    assert np.array_equal(fenetre[: SR], audio[int(passages[0][0] * SR): int(passages[0][0] * SR) + SR])


class _Detecteur:
    def __init__(self, probas: dict[str, float]) -> None:
        self.probas, self.appels = probas, 0

    def __call__(self, extrait: np.ndarray) -> dict[str, float]:
        self.appels += 1
        return self.probas


CONNUES = ("fr", "en", "de")
LONGUE = np.concatenate([np.zeros(25 * SR, np.float32), _parole(60)])
COURTE = np.concatenate([np.zeros(25 * SR, np.float32), _parole(6)])


def test_une_langue_demandee_passe_avant_tout_sans_detection() -> None:
    detecteur = _Detecteur({"en": 0.9})
    d = lp.decider_langue(LONGUE, demandee="fr", secours="de", detecter=detecteur, connues=CONNUES)
    assert (d.langue, d.source, detecteur.appels) == ("fr", lp.DEMANDEE, 0)


def test_assez_de_parole_donne_la_langue_detectee() -> None:
    d = lp.decider_langue(LONGUE, demandee=None, secours="de",
                          detecter=_Detecteur({"fr": 0.97, "en": 0.03}), connues=CONNUES)
    assert (d.langue, d.source) == ("fr", lp.PAROLE)
    assert d.parole_s >= lp.PAROLE_MIN_S and d.provenance()["probability"] == 0.97


def test_trop_peu_de_parole_prend_la_langue_du_compte() -> None:
    d = lp.decider_langue(COURTE, demandee=None, secours="FR ",
                          detecter=_Detecteur({"en": 0.9}), connues=CONNUES)
    assert (d.langue, d.source) == ("fr", lp.COMPTE)
    assert 0 < d.parole_s < lp.PAROLE_MIN_S


def test_une_probabilite_faible_prend_aussi_la_langue_du_compte() -> None:
    d = lp.decider_langue(LONGUE, demandee=None, secours="de",
                          detecter=_Detecteur({"fr": 0.4, "en": 0.35}), connues=CONNUES)
    assert (d.langue, d.source) == ("de", lp.COMPTE)


@pytest.mark.parametrize("secours", [None, "", "auto", "__other__", "klingon"])
def test_sans_langue_de_compte_valable_la_langue_devinee_est_dite_non_confirmee(secours) -> None:
    d = lp.decider_langue(COURTE, demandee=None, secours=secours,
                          detecter=_Detecteur({"en": 0.9}), connues=CONNUES)
    assert (d.langue, d.source) == ("en", lp.NON_CONFIRMEE)


def test_sans_parole_ni_compte_whisper_detecte_comme_avant() -> None:
    detecteur = _Detecteur({"en": 0.9})
    d = lp.decider_langue(np.zeros(60 * SR, np.float32), demandee=None, secours=None,
                          detecter=detecteur, connues=CONNUES)
    assert (d.langue, d.source, detecteur.appels) == (None, lp.WHISPER, 0)


def test_le_moteur_whisper_transcrit_dans_la_langue_decidee_et_le_dit(monkeypatch) -> None:
    """Bout à bout dans le moteur, `mlx_whisper` remplacé : la langue décidée sur la parole est
    passée à la transcription (Whisper ne la redétecte pas), annoncée, et gardée pour la provenance."""
    appels: list[dict] = []
    fake = types.ModuleType("mlx_whisper")

    def transcrire(audio, **k):
        appels.append(k)
        return {"segments": [{"text": "bonjour", "start": 25.0, "end": 26.0}], "language": k["language"]}

    fake.transcribe = transcrire
    audio_mod = types.ModuleType("mlx_whisper.audio")
    audio_mod.load_audio = lambda p: LONGUE
    monkeypatch.setitem(sys.modules, "mlx_whisper", fake)
    monkeypatch.setitem(sys.modules, "mlx_whisper.audio", audio_mod)
    monkeypatch.setattr(stt_whisper, "_modele_en_cache", lambda repo: True)
    moteur = stt_whisper.WhisperEngine("mlx-community/whisper-x")
    monkeypatch.setattr(moteur, "_detecter", _Detecteur({"fr": 0.98, "en": 0.02}))

    codes: list[str] = []
    tr = moteur.transcribe(Path("x.wav"), progress=lambda p, m: codes.append(getattr(m, "code", "")))

    assert appels[0]["language"] == "fr"
    assert "step.language.speech" in codes
    assert tr.decision_langue["source"] == lp.PAROLE and tr.language == "fr"


def test_la_provenance_du_transcript_dit_comment_la_langue_a_ete_decidee() -> None:
    from core import provenance

    decision = lp.DecisionLangue("fr", lp.PAROLE, 30.0, 0.97).provenance()
    commun = dict(engine="whisper", model="m", language_requested=None, timestamps=True, diarized=False,
                  profiled=False, input_pcm_sha256="a" * 64, artifact_status="checked",
                  artifact_policy="whisper_hallucination_v1", artifact_policy_version=1)
    avec = provenance.transcript_fingerprint(**commun, language_decision=decision)
    assert avec["stt"]["language_decision"] == {"language": "fr", "source": "speech", "speech_seconds": 30.0,
                                                "probability": 0.97}
    assert "language_decision" not in provenance.transcript_fingerprint(**commun)["stt"]   # Voxtral, avant


def test_cohere_ne_lit_que_le_prefixe_et_les_trois_zones_tirees(monkeypatch, tmp_path):
    from core import stt_cohere

    total = 780 * SR
    prefixe = b"\x01\x00" * (30 * SR)
    lectures = []

    class Wav:
        def __enter__(self):
            self.position = 0
            return self

        def __exit__(self, *_):
            pass

        def getframerate(self):
            return SR

        def getnchannels(self):
            return 1

        def getsampwidth(self):
            return 2

        def getnframes(self):
            return total

        def setpos(self, position):
            self.position = position

        def readframes(self, taille):
            lectures.append((self.position, taille))
            return prefixe if taille == 30 * SR else bytes(2 * taille)

    monkeypatch.setattr(stt_cohere.wave, "open", lambda *_: Wav())
    monkeypatch.setattr(lp, "parole_de_zone", lambda audio: audio[:0])
    zones_tirees = lp.bornes_zones_cohere(prefixe, total)
    zones = stt_cohere._parole_avant_transcription(tmp_path / "long.wav")
    assert lectures == [(0, 30 * SR), *zones_tirees]
    assert [zone.debut for zone in zones] == [debut for debut, _ in zones_tirees]


@pytest.mark.parametrize(("secondes", "fenetres"), [(14, []), (15, [15]), (30, [30]), (53, [30, 23]), (60, [30, 30])])
def test_cohere_divise_la_parole_en_fenetres_et_moyenne_les_probabilites(secondes, fenetres):
    appels = {False: [], True: []}

    def construire_detecteur(turbo):
        def detecter(extrait):
            appels[turbo].append(len(extrait) / SR)
            return {"fr": 0.97, "ar": 0.03} if len(appels[turbo]) == 1 else {"fr": 0.43, "ar": 0.57}
        return detecter

    zone = lp.ZoneParole(0, np.zeros(secondes * SR))
    decision = lp.decider_langue_cohere([zone], "it", construire_detecteur)
    assert appels[False] == fenetres
    assert appels[True] == (fenetres if secondes > 30 else [])
    assert decision.parole_s == secondes
    if secondes < 15:
        assert (decision.langue, decision.source, decision.raison) == ("it", lp.COMPTE, "insufficient_speech")
    elif secondes <= 30:
        assert (decision.langue, decision.source) == ("fr", lp.PAROLE)
    else:
        assert decision.provenance() == {
            "language": "it", "source": "account", "reason": "account_low_confidence",
            "detected_language": "fr", "speech_seconds": secondes,
            "probability": {53: 0.736, 60: 0.7}[secondes],
            "detection_zones": [{
                "start_seconds": 0.0, "speech_seconds": secondes, "detected_language": "fr",
                "probability": {53: 0.736, 60: 0.7}[secondes],
            }],
        }


@pytest.mark.parametrize(("compte", "proba", "attendue"), [("fr", 0.8, "ar"), ("ru", 0.7, "ar"), (None, 0.5, "ar")])
def test_cohere_ne_force_pas_un_compte_incompatible_ou_une_detection_confiante(compte, proba, attendue):
    zone = lp.ZoneParole(0, np.zeros(25 * SR))
    decision = lp.decider_langue_cohere([zone], compte, lambda _turbo: lambda _: {"ar": proba})
    assert (decision.langue, decision.source, decision.raison) == (attendue, lp.PAROLE, None)
