import sys
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from core import config, langue_parole as lp, stt_cohere


def test_tirage_stable_et_zones_entierement_dans_leur_tiers():
    total = 780 * lp.SAMPLE_RATE + 11
    debut_audio = b"\x01\x00" * (30 * lp.SAMPLE_RATE)
    zones = lp.bornes_zones_cohere(debut_audio, total)
    assert zones == lp.bornes_zones_cohere(debut_audio, total)
    assert zones != lp.bornes_zones_cohere(debut_audio[::-1], total)
    assert zones != lp.bornes_zones_cohere(debut_audio, total + 1)
    assert len(zones) == 3
    for i, (debut, taille) in enumerate(zones):
        assert taille == 120 * lp.SAMPLE_RATE
        assert i * total // 3 <= debut < debut + taille <= (i + 1) * total // 3


def test_wav_de_moins_de_six_minutes_lu_entierement(tmp_path, monkeypatch):
    chemin = tmp_path / "court.wav"
    pcm = np.zeros(210 * lp.SAMPLE_RATE, dtype="<i2")
    pcm[-1] = 100
    with wave.open(str(chemin), "wb") as wav:
        wav.setparams((1, 2, lp.SAMPLE_RATE, 0, "NONE", "not compressed"))
        wav.writeframes(pcm.tobytes())
    monkeypatch.setattr(lp, "parole_de_zone", lambda audio: audio)
    zone, = stt_cohere._parole_avant_transcription(chemin)
    assert zone.debut == 0
    assert len(zone.parole) == len(pcm)
    assert zone.parole[-1] == pcm[-1] / 32768


@pytest.mark.parametrize("base, turbo_attendu", [
    (({"fr": 0.96}, {"fr": 0.95}, {"fr": 0.92}), False),
    (({"fr": 0.96}, {"fr": 0.95}, {"en": 0.96}), True),
    (({"fr": 0.76}, {"fr": 0.75}, {"fr": 0.77}), True),
    (({"ru": 0.96}, {"ru": 0.95}, {"ru": 0.97}), True),
])
def test_turbo_relit_les_memes_fenetres_si_necessaire(base, turbo_attendu):
    dates = [50, 315, 625]
    zones = [
        lp.ZoneParole(date * lp.SAMPLE_RATE, np.full(int(duree * lp.SAMPLE_RATE), i, dtype=np.float32))
        for i, (date, duree) in enumerate(zip(dates, (91, 61, 17)))
    ]
    appels = {False: [], True: []}

    def construire_detecteur(turbo):
        def detecter(extrait):
            appels[turbo].append((int(extrait[0]), len(extrait)))
            return {"fr": 0.99} if turbo else base[int(extrait[0])]
        return detecter

    decision = lp.decider_langue_cohere(zones, "en", construire_detecteur)
    assert decision.langue == "fr"
    assert appels[False] == [(0, 30 * lp.SAMPLE_RATE)] * 3 + [(0, lp.SAMPLE_RATE)] + [
        (1, 30 * lp.SAMPLE_RATE), (1, 30 * lp.SAMPLE_RATE), (1, lp.SAMPLE_RATE), (2, 17 * lp.SAMPLE_RATE),
    ]
    assert appels[True] == (appels[False] if turbo_attendu else [])
    details = decision.provenance()["detection_zones"]
    assert [zone["start_seconds"] for zone in details] == dates
    assert [zone["speech_seconds"] for zone in details] == [91, 61, 17]
    assert [zone["probability"] for zone in details] == ([0.99] * 3 if turbo_attendu else [0.96, 0.95, 0.92])
    assert decision.probabilite == pytest.approx(0.99 if turbo_attendu else (0.96 * 91 + 0.95 * 61 + 0.92 * 17) / 169)


def test_premier_usage_annonce_et_telecharge_uniquement_la_revision_base(monkeypatch, tmp_path):
    appels = []
    monkeypatch.setattr(stt_cohere, "_snapshot_en_cache", lambda *_: None)

    def telecharger(repo, **kw):
        appels.append("snapshot")
        assert repo == config.WHISPER_DETECTION_MODEL
        assert kw == {
            "revision": config.WHISPER_DETECTION_REVISION,
            "token": False,
            "allow_patterns": ("config.json", "weights.npz"),
        }
        return str(tmp_path)

    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=telecharger))
    dossier = stt_cohere._dossier_detecteur_base(lambda _, message: appels.append(message.pour_evenement()))
    assert dossier == tmp_path
    assert appels == [{
        "code": "step.model.languageDetectorDownloading",
        "params": {"size": 144},
        "message": "Downloading the language detector, once only (144 MB)",
    }, "snapshot"]


@pytest.mark.parametrize("turbo_en_cache", [False, True])
def test_la_seconde_ecoute_annonce_le_telechargement_si_turbo_est_absent(
    monkeypatch, tmp_path, turbo_en_cache,
):
    from core import stt_whisper

    zone = lp.ZoneParole(0, np.zeros(20 * lp.SAMPLE_RATE, dtype=np.float32))
    monkeypatch.setattr(stt_cohere, "_parole_avant_transcription", lambda _: [zone])
    monkeypatch.setattr(stt_cohere, "_dossier_detecteur_base", lambda _: tmp_path)
    monkeypatch.setattr(stt_cohere, "_charger_cohere", lambda _: SimpleNamespace(
        generate=lambda *_a, **_kw: SimpleNamespace(segments=[]),
    ))

    def en_cache(nom):
        assert nom == config.WHISPER_MODEL
        return turbo_en_cache

    def detecter(self, _extrait):
        return {"fr": 0.95 if self.model_name == config.WHISPER_MODEL else 0.75}

    monkeypatch.setattr(stt_whisper, "_modele_en_cache", en_cache)
    monkeypatch.setattr(stt_whisper.WhisperEngine, "_detecter", detecter)
    etapes = []
    moteur = stt_cohere.CohereEngine()
    moteur.transcribe(tmp_path / "source.wav", progress=lambda fraction, msg: etapes.append((fraction, msg)))

    codes = [message.code for _, message in etapes]
    attendus = ["step.language.listeningWhole", "step.language.listeningCloser"]
    if not turbo_en_cache:
        attendus.append("step.model.downloading")
        assert etapes[2][1].params == {"what": "Whisper"}
    assert codes == [*attendus, "step.language.recognisedWhole", "step.transcription", "step.transcription.done"]
    assert [fraction for fraction, _ in etapes] == sorted(fraction for fraction, _ in etapes)


def test_wav_incompatible_ne_charge_aucun_detecteur_et_passe_a_whisper(tmp_path, monkeypatch):
    from core import stt_whisper
    from core.stt_base import Transcript

    chemin = tmp_path / "invalide.wav"
    chemin.write_bytes(b"RIFF")
    monkeypatch.setattr(stt_cohere, "_dossier_detecteur_base", lambda _: pytest.fail("Base chargé"))
    monkeypatch.setattr(stt_cohere, "_charger_cohere", lambda _: pytest.fail("Cohere chargé"))
    monkeypatch.setattr(stt_whisper.WhisperEngine, "_detecter", lambda *_: pytest.fail("Turbo détecteur chargé"))

    def transcrire(self, path, *, progress, on_partial, langue_secours):
        assert path == chemin
        assert self.language is None
        assert langue_secours == "en"
        return Transcript([], "", "fr", decision_langue={"source": "speech", "language": "fr"})

    monkeypatch.setattr(stt_whisper.WhisperEngine, "transcribe", transcrire)
    moteur = stt_cohere.CohereEngine()
    resultat = moteur.transcribe(chemin, langue_secours="en")
    assert moteur.name == "whisper"
    assert resultat.decision_langue["fallback_reason"] == "detection_wav_unreadable"
    assert resultat.decision_langue["cohere_attempt"]["reason"] == "detection_wav_unreadable"
