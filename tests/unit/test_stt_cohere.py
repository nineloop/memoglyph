from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import yaml

from core import config, docid, langue_parole, pipeline, stt, stt_cohere
from core.diarization import SpeakerTurn
from core.merge import merge_speakers
from core.points_reprise import PointsReprise
from core.stt_base import Segment, Transcript


def test_langues_cohere_et_confiance():
    langues = set("ar de el en es fr it ja ko nl pl pt vi zh".split())
    assert langue_parole.LANGUES_COHERE == langues
    choisie = langue_parole.langue_pour_cohere
    decision = langue_parole.DecisionLangue
    assert {langue for langue in langues if choisie(decision(langue, langue_parole.PAROLE))} == langues
    assert choisie(decision("FR", langue_parole.DEMANDEE)) == "fr"
    assert choisie(decision("ru", langue_parole.PAROLE)) is None
    assert choisie(decision("fr", langue_parole.COMPTE)) == "fr"
    for source in (langue_parole.NON_CONFIRMEE, langue_parole.WHISPER):
        assert choisie(decision("fr", source)) is None


def test_phrases_cohere_silence_strict_et_ponctuation():
    mots = [
        {"word": "你好", "start": 0.0, "end": 0.5},
        {"word": "世界！", "start": 1.0, "end": 1.4},
        {"word": "明天", "start": 1.5, "end": 1.8},
        {"word": "再见。", "start": 2.31, "end": 2.6},
    ]
    assert stt_cohere.phrases_depuis_mots(mots, "zh") == [
        Segment(0.0, 1.4, "你好世界！"), Segment(1.5, 1.8, "明天"), Segment(2.31, 2.6, "再见。"),
    ]


@pytest.fixture
def mots_enregistres():
    """Sortie de Cohere avec `word_timestamps=True` sur 6 s de parole synthétique."""
    fichier = Path(__file__).parents[1] / "fixtures" / "cohere-mots-synthetiques.json"
    return json.loads(fichier.read_text(encoding="utf-8"))


def test_fusion_des_voix_sur_les_mots_enregistres(mots_enregistres):
    segments = stt_cohere.phrases_depuis_mots(mots_enregistres, "fr")
    assert [(s.start, s.end, s.text) for s in segments] == [
        (0.0, 2.12, "Bonjour, le train arrive à quelle heure"),
        (3.37, 3.98, "À 8 heures."),
        (4.43, 5.75, "Le quai reste à vérifier."),
    ]
    retires = []
    voix, etiquettes = merge_speakers(segments, [
        SpeakerTurn(0.0, 2.2, "A"), SpeakerTurn(3.37, 3.98, "petite"),
        SpeakerTurn(4.0, 5.9, "B"), SpeakerTurn(6.0, 70.0, "A"), SpeakerTurn(70.0, 135.0, "B"),
    ], locuteurs_retires=retires)
    assert [segment.speaker for segment in voix] == ["Speaker 1", "Speaker 2", "Speaker 2"]
    assert etiquettes == {"A": "Speaker 1", "B": "Speaker 2"}
    assert retires == ["petite"]


def test_revision_exigee_localement(monkeypatch, tmp_path):
    class LocalEntryNotFoundError(Exception):
        pass

    def cache(repo, *, revision, local_files_only):
        assert (repo, revision, local_files_only) == (config.COHERE_STT_MODEL, config.COHERE_STT_REVISION, True)
        if not tmp_path.joinpath("config.json").exists():
            raise LocalEntryNotFoundError("Absent du cache")
        return str(tmp_path)

    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=cache))
    monkeypatch.setitem(sys.modules, "huggingface_hub.errors", SimpleNamespace(LocalEntryNotFoundError=LocalEntryNotFoundError))
    assert stt_cohere._dossier_en_cache() is None
    for nom in ("config.json", "processor_config.json", "tokenizer.json"):
        (tmp_path / nom).touch()
    assert stt_cohere._dossier_en_cache() is None
    (tmp_path / "model.safetensors").touch()
    assert stt_cohere._dossier_en_cache() == tmp_path


@pytest.mark.parametrize("choix, attendu", [
    ("compatible", "cohere"), ("confirmee", "cohere"), ("compte", "cohere"),
    ("cache-absent", "whisper"), ("hub-absent", "whisper"), ("langue-inconnue", "whisper"),
    ("non-confirmee", "whisper"), ("sans-compte-compatible", "whisper"),
])
def test_moteur_servi_et_politique_au_point_de_reprise(monkeypatch, tmp_path, mots_enregistres, isolated_stores, choix, attendu):
    from core import diarization, stt_whisper

    dossier = tmp_path / "snapshot"
    monkeypatch.setattr(stt_cohere, "_poids", None)
    if choix == "hub-absent":
        monkeypatch.setitem(sys.modules, "huggingface_hub", None)
    else:
        monkeypatch.setattr(stt_cohere, "_dossier_en_cache", lambda: None if choix == "cache-absent" else dossier)
    if choix == "cache-absent":
        def hors_ligne():
            raise OSError("Hors ligne")
        monkeypatch.setattr(stt_cohere, "_telecharger_modele", hors_ligne)
    appels, detection, reception, progression = [], [], [], []
    auto = choix in ("confirmee", "non-confirmee", "compte", "sans-compte-compatible")
    parole = 19.0 if choix in ("confirmee", "non-confirmee") else 3.0
    langue = "ru" if choix == "langue-inconnue" else "fr"
    compte = "ru" if choix == "sans-compte-compatible" else "fr"
    audio = np.zeros(int(parole * langue_parole.SAMPLE_RATE), dtype=np.float32)
    monkeypatch.setattr(stt_cohere, "_parole_avant_transcription", lambda _: [langue_parole.ZoneParole(0, audio)])
    monkeypatch.setattr(stt_cohere, "_dossier_detecteur_base", lambda _: dossier)

    def detecter(self, extrait):
        assert len(extrait) == parole * langue_parole.SAMPLE_RATE
        detection.append(self.model_name)
        return {"fr": 0.4 if choix == "non-confirmee" else 0.95}

    monkeypatch.setattr(stt_whisper.WhisperEngine, "_detecter", detecter)
    monkeypatch.setattr(stt_whisper, "_modele_en_cache", lambda _: True)

    def transcrire_whisper(self, chemin, *, progress, on_partial, langue_secours):
        appels.append("whisper")
        assert self.language == (None if auto else langue)
        return Transcript([Segment(0.0, 2.0, "Bonjour")], "Bonjour", "fr")

    monkeypatch.setattr(stt_whisper.WhisperEngine, "transcribe", transcrire_whisper)

    def generer(chemin, *, language, sample_rate, word_timestamps):
        appels.append("cohere")
        assert chemin == source and language == "fr" and sample_rate == 16000 and word_timestamps
        return SimpleNamespace(segments=[{"words": mots_enregistres[:4]}, {"words": mots_enregistres[4:]}])

    def chargeur(chemin, *, strict):
        assert chemin == dossier and strict
        return SimpleNamespace(generate=generer)

    monkeypatch.setitem(sys.modules, "mlx_audio.stt.utils", SimpleNamespace(load=chargeur))
    monkeypatch.setattr(pipeline.media, "validate_input", lambda path: path)
    monkeypatch.setattr(pipeline.media, "probe_duration", lambda path: 6.0)
    monkeypatch.setattr(pipeline.media, "to_wav16k", lambda *a, **k: source)
    monkeypatch.setattr(pipeline.media, "pcm_sha256", lambda path: "a" * 64)
    projet_id = docid.nouveau()
    monkeypatch.setattr(pipeline, "_project_id_for_output", lambda path: projet_id)
    monkeypatch.setattr(diarization, "diarize", lambda *a, **kw: SimpleNamespace(
        turns=[SpeakerTurn(0.0, 5.9, "A")], embeddings={},
    ))
    for nom in ("archive_audio", "archive_faithful", "keep_original"):
        monkeypatch.setattr(pipeline.media, nom, lambda *a, **k: None)
    source = tmp_path / "train.wav"
    source.write_bytes(b"RIFF")
    journal = tmp_path / "traitement"
    journal.mkdir()
    points = {}
    reprise = PointsReprise(journal, lambda point: points.update({point.etape: point}), points)
    options = dict(language=None if auto else langue, langue_secours=compte, diarize_on=True, profile_on=False,
                   output_dir=tmp_path, on_partial=reception.append, reprise=reprise,
                   progress=lambda _frac, message: progression.append(getattr(message, "code", "")))

    chemin, contenu = pipeline.run(source, **options)
    meta = yaml.safe_load(contenu.split("---", 2)[1])
    assert (meta["engine"], meta["pipeline"]["stt"]["engine"]) == (attendu, attendu)
    assert meta["diarization"] is True
    decision = meta["pipeline"]["stt"]["language_decision"]
    if attendu == "cohere":
        assert stt_cohere._poids is None, "le pipeline doit rendre les poids même sans profilage"
        assert meta["model"] == f"{config.COHERE_STT_MODEL}@{config.COHERE_STT_REVISION}"
        assert (meta["artifact_status"], meta["artifact_policy"]) == ("unchecked", "cohere.non-mesure")
        assert reception == ["Bonjour, le train arrive à quelle heure À 8 heures. Le quai reste à vérifier."]
        if auto:
            assert (decision["source"], decision["speech_seconds"]) == (
                ("speech", 19.0) if choix == "confirmee" else ("account", 3.0)
            )
            if choix == "confirmee":
                assert decision["detection_model"] == config.WHISPER_DETECTION_MODEL
                assert decision["detection_revision"] == config.WHISPER_DETECTION_REVISION
    else:
        assert meta["model"] == config.WHISPER_MODEL
        assert (meta["artifact_status"], meta["artifact_policy"]) == ("checked", "artifacts.scrub")
        assert decision["fallback_reason"] == {
            "cache-absent": "cohere_unavailable", "hub-absent": "cohere_unavailable",
            "langue-inconnue": "unsupported_language", "non-confirmee": "language_unconfirmed",
            "sans-compte-compatible": "insufficient_speech",
        }[choix]
        if choix == "non-confirmee":
            assert decision["cohere_attempt"]["detection_model"] == config.WHISPER_MODEL
    assert ("step.language.listeningWhole" in progression) == auto
    assert ("step.language.listeningCloser" in progression) == (choix == "non-confirmee")
    assert ("step.language.recognisedWhole" in progression) == (choix == "confirmee")
    assert ("step.language.insufficientSpeech" in progression) == (choix == "sans-compte-compatible")
    assert ("step.language.insufficientSpeechAccount" in progression) == (choix == "compte")
    assert ("step.transcription.cohereUnavailable" in progression) == (choix in ("cache-absent", "hub-absent"))
    assert ("step.transcription.cohereUnsupportedLanguage" in progression) == (choix == "langue-inconnue")
    assert meta["pipeline"]["stt"]["model"] == meta["model"]
    assert pipeline.run(source, **options)[0] == chemin
    assert appels == [attendu]
    assert detection == {
        "confirmee": [config.WHISPER_DETECTION_MODEL],
        "non-confirmee": [config.WHISPER_DETECTION_MODEL, config.WHISPER_MODEL],
    }.get(choix, [])


def test_langue_imposee_charge_et_reutilise_cohere_sans_importer_whisper(monkeypatch, tmp_path):
    monkeypatch.setattr(stt_cohere, "_poids", None)
    monkeypatch.setitem(sys.modules, "core.stt_whisper", None)
    monkeypatch.setitem(sys.modules, "mlx_whisper", None)
    monkeypatch.setattr(stt_cohere, "_dossier_en_cache", lambda: None)
    appels = []

    def telecharger(repo, **kw):
        appels.append("snapshot")
        assert repo == config.COHERE_STT_MODEL and kw["revision"] == config.COHERE_STT_REVISION
        assert kw["token"] is False and "model.safetensors" in kw["allow_patterns"]
        return str(tmp_path)

    def load(chemin, *, strict):
        appels.append("load")
        assert chemin == tmp_path and strict
        return SimpleNamespace(generate=lambda *a, **kw: SimpleNamespace(segments=[]))

    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=telecharger))
    monkeypatch.setitem(sys.modules, "mlx_audio.stt.utils", SimpleNamespace(load=load))
    for _ in range(2):
        moteur = stt.get_engine(language="fr")
        moteur.transcribe(tmp_path / "train.wav", progress=lambda _fraction, message: appels.append(message.code))
        assert moteur.name == "cohere"
    assert appels.index("step.model.cohereDownloading") < appels.index("snapshot")
    assert appels.count("snapshot") == appels.count("load") == 1
    stt.unload()
    assert stt_cohere._poids is None


def test_annulation_de_la_progression_ne_declenche_pas_le_repli(monkeypatch, tmp_path):
    monkeypatch.setattr(stt_cohere, "_poids", None)
    monkeypatch.setattr(stt_cohere, "_dossier_en_cache", lambda: None)
    monkeypatch.setitem(sys.modules, "mlx_audio.stt.utils", SimpleNamespace(load=lambda *_a, **_kw: None))
    monkeypatch.setattr(stt_cohere, "_telecharger_modele", lambda: pytest.fail("téléchargement après annulation"))

    def annuler(_fraction, _message):
        raise RuntimeError("annulé")

    with pytest.raises(RuntimeError, match="annulé"):
        stt.get_engine(language="fr").transcribe(tmp_path / "train.wav", progress=annuler)
