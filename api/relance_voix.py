"""Réattribution des voix à partir d'un transcript et de son audio conservé."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
from contextlib import suppress
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Callable

from yaml import safe_dump

from core import config, diarization, docid, library, media, merge, messages, provenance, semantic, voiceprint
from core.points_reprise import Locuteurs, PointsReprise, ecrire_atomiquement
from core.stt_base import Segment, Transcript

from .file_attente import OptionsRelanceVoix

_LOG = logging.getLogger(__name__)
_FIN_ENTETE = re.compile(rb"^---(?=\r?$)", re.MULTILINE)
_HEURE = re.compile(rb"\[(\d{2,}):([0-5]\d):([0-5]\d)\][ \t]+(\S.*)")
_AUDIO_TEMPORAIRE = "audio-temporaire"


class _LocuteursRelance(Locuteurs):
    # Les points de reprise antérieurs à la règle utilisaient la version 1.
    version_fusion: int = 1
    petits_locuteurs_retires: tuple[str, ...] = ()


class RelanceVoixRefusee(RuntimeError):
    def __init__(self, raison: str, message: str) -> None:
        self.code = f"voices.redo.{raison}"
        super().__init__(messages.Message(self.code, message))


def installation_disponible() -> bool:
    try:
        metadata.version("pyannote.audio")
    except metadata.PackageNotFoundError:
        return False
    return bool(config.HF_TOKEN)


@dataclass(frozen=True)
class Document:
    fichier: Path
    brut: bytes
    version: os.stat_result
    meta: dict
    corps: bytes

    def empreinte(self) -> str:
        # Un échec de relance peut changer sa propre raison sans changer le document à retraiter.
        meta = {k: v for k, v in self.meta.items() if k != "diarization_error"}
        return hashlib.sha256(_entete(meta) + self.corps).hexdigest()


def _entete(meta: dict) -> bytes:
    contenu = safe_dump(meta, allow_unicode=True, sort_keys=False, width=10_000)
    return f"---\n{contenu}---".encode()


def _version(stat: os.stat_result) -> tuple:
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def lire(fichier: Path) -> Document:
    if fichier.is_symlink():
        raise RelanceVoixRefusee("document", "Le transcript est indisponible.")
    try:
        with fichier.open("rb") as lecture:
            brut = lecture.read()
            version = os.fstat(lecture.fileno())
        meta, _ = library._strict_frontmatter(brut.decode().replace("\r\n", "\n"))
        fin = _FIN_ENTETE.search(brut, brut.index(b"\n") + 1)
        if fin is None:
            raise ValueError("Front-matter incomplet")
        return Document(fichier, brut, version, meta, brut[fin.end():])
    except (OSError, ValueError) as exc:
        raise RelanceVoixRefusee("document", "Le transcript est indisponible.") from exc


def _lignes(doc: Document) -> list[tuple[int, float, str]]:
    lignes = doc.corps.splitlines(keepends=True)
    candidats = [(i, ligne.strip()) for i, ligne in enumerate(lignes) if ligne.strip()]
    if candidats and candidats[0][1].startswith(b"# "):
        candidats = candidats[1:]
    if doc.meta.get("profiled"):
        # Le writer place le résumé avant cette section dans les deux langues.
        debut = next((i for i, (_numero, ligne) in enumerate(candidats) if ligne == b"## Transcript"), None)
        candidats = candidats[debut + 1:] if debut is not None else []
    resultat: list[tuple[int, float, str]] = []
    for numero, ligne in candidats:
        match = _HEURE.fullmatch(ligne)
        if match is None:
            raise RelanceVoixRefusee("timestamps", "Le transcript comporte des lignes sans heure lisible.")
        heures, minutes, secondes = (int(match[i]) for i in (1, 2, 3))
        instant = heures * 3600 + minutes * 60 + secondes
        if resultat and instant < resultat[-1][1]:
            raise RelanceVoixRefusee("timestamps", "Les heures du transcript ne sont pas dans l’ordre.")
        resultat.append((numero, instant, match[4].decode()))
    if not resultat:
        raise RelanceVoixRefusee("timestamps", "Le transcript ne contient aucune phrase horodatée.")
    return resultat


def _audio(identifiant: str) -> Path:
    racine = library.OUTPUT_DIR
    original = media.original_path(identifiant, root=racine)
    if original is not None and original.is_file() and not original.is_symlink():
        return original
    fidele = media.faithful_path(identifiant, root=racine)
    if fidele.is_file() and not fidele.is_symlink():
        return fidele
    raise RelanceVoixRefusee("audioMissing", "L’audio original ou fidèle est indisponible.")


def verifier(doc: Document) -> tuple[Path, list[tuple[int, float, str]]]:
    if doc.meta.get("interrupted"):
        raise RelanceVoixRefusee("interrupted", "Ce transcript est provisoire.")
    if doc.meta.get("type") == "report" or not docid.est_valide(doc.meta.get("id")):
        raise RelanceVoixRefusee("document", "Le transcript ne possède pas d’identifiant utilisable.")
    if doc.meta.get("diarization"):
        raise RelanceVoixRefusee("alreadyDone", "Les voix de ce transcript sont déjà séparées.")
    lignes = _lignes(doc)
    audio = _audio(doc.meta["id"])
    if not installation_disponible():
        raise RelanceVoixRefusee("setup", "La séparation des voix n’est pas installée ou son accès est indisponible.")
    return audio, lignes


def etat_reunion(reunion: dict, *, ecriture: bool, resoudre: Callable[[str], Path | None]) -> dict:
    retenu = reunion.get("preferred_transcript")
    doc = None
    if retenu is not None and not reunion.get("diarization"):
        chemin = resoudre(retenu["name"])
        if chemin is not None:
            with suppress(RelanceVoixRefusee):
                doc = lire(chemin)
    return etat_document(doc, ecriture=ecriture)


def etat_document(doc: Document | None, *, ecriture: bool) -> dict:
    etat = {"voix_a_refaire": False, "relance_voix_possible": False, "relance_voix_indisponible": None}
    if doc is None or doc.meta.get("interrupted") or doc.meta.get("diarization"):
        return etat
    etat["voix_a_refaire"] = True
    if not ecriture:
        etat["relance_voix_indisponible"] = "voices.redo.readOnly"
    else:
        try:
            verifier(doc)
        except RelanceVoixRefusee as exc:
            etat["relance_voix_indisponible"] = exc.code
        else:
            etat["relance_voix_possible"] = True
    return etat


def _segments(lignes: list[tuple[int, float, str]], duree: float) -> list[Segment]:
    segments = []
    for i, (_numero, debut, texte) in enumerate(lignes):
        fin = lignes[i + 1][1] if i + 1 < len(lignes) else max(debut, duree)
        if debut > duree + 0.5:
            raise RelanceVoixRefusee("timestamps", "Les heures dépassent la durée de l’audio.")
        # Les heures à la seconde peuvent ramener une phrase entière à zéro.
        segments.append(Segment(start=debut if debut != fin else max(0.0, debut - 0.5),
                                end=fin if debut != fin else debut + 0.5, text=texte))
    return segments


def _calculer(audio: Path, lignes: list[tuple[int, float, str]], doc: Document, reprise: PointsReprise,
              progres: Callable) -> _LocuteursRelance:
    version = audio.stat()
    cache = reprise.dossier / _AUDIO_TEMPORAIRE / f"{version.st_mtime_ns}-{version.st_ctime_ns}"
    wav = media.to_wav16k(audio, cache, atomique=True)
    empreinte_attendue = doc.meta.get("input_pcm_sha256")
    pipeline = doc.meta.get("pipeline")
    provenance_audio = pipeline.get("audio") if isinstance(pipeline, dict) else None
    if not empreinte_attendue and isinstance(provenance_audio, dict):
        empreinte_attendue = provenance_audio.get("input_pcm_sha256")
    if empreinte_attendue and media.pcm_sha256(wav) != empreinte_attendue:
        raise RelanceVoixRefusee("audioDigest", "L’empreinte de l’audio diffère de celle du transcript.")
    if _version(audio.stat()) != _version(version):
        raise RelanceVoixRefusee("audioDigest", "L’audio a changé pendant le traitement.")
    segments = _segments(lignes, media.probe_duration(wav))
    try:
        tours = diarization.diarize(wav, config.HF_TOKEN, progress=lambda f, m: progres(0.1 + 0.7 * f, m))
    except Exception as exc:  # noqa: BLE001 — une panne de la diarisation doit être inscrite dans le document
        raise RelanceVoixRefusee("failed", f"La séparation des voix a échoué ({type(exc).__name__}).") from None
    locuteurs_retires: list[str] = []
    etiquetes, correspondance = merge.merge_speakers(segments, tours.turns, locuteurs_retires=locuteurs_retires)
    if not correspondance:
        raise RelanceVoixRefusee("noVoices", "Aucune voix n’a été trouvée dans le transcript.")
    empreintes = {correspondance[brut]: valeur for brut, valeur in tours.embeddings.items() if brut in correspondance}
    return _LocuteursRelance(
        texte=Transcript(segments=etiquetes, full_text=""), diarise=True, empreintes=empreintes,
        version_fusion=provenance.DIARIZATION_MERGE_VERSION, petits_locuteurs_retires=tuple(locuteurs_retires),
    )


def _ecrire(doc: Document, meta: dict, corps: bytes) -> None:
    try:
        courant = lire(doc.fichier)
    except RelanceVoixRefusee:
        raise RelanceVoixRefusee("changed", "Le transcript a été déplacé pendant le traitement.") from None
    if _version(courant.version) != _version(doc.version) or courant.brut != doc.brut:
        raise RelanceVoixRefusee("changed", "Le transcript a changé pendant le traitement.")
    ecrire_atomiquement(doc.fichier, _entete(meta) + corps)


def _corps_etiquete(corps: bytes, lignes: list[tuple[int, float, str]], voix: Locuteurs) -> bytes:
    ajouts = {numero: f"**{segment.speaker or 'Speaker ?'}** ".encode()
              for (numero, _debut, _texte), segment in zip(lignes, voix.texte.segments, strict=True)}
    nouveau = [ajouts.get(i, b"") + ligne for i, ligne in enumerate(corps.splitlines(keepends=True))]
    if b"".join(ligne[len(ajouts.get(i, b"")):] for i, ligne in enumerate(nouveau)) != corps:
        raise RelanceVoixRefusee("changed", "Le corps du transcript ne serait pas préservé.")
    return b"".join(nouveau)


def _finaliser(doc: Document, voix: Locuteurs | None) -> dict:
    if voix is not None:
        try:
            voiceprint.save_embeddings(doc.meta["id"], voix.empreintes, root=library.OUTPUT_DIR)
        except (OSError, ValueError) as exc:
            _LOG.warning("Enregistrement des empreintes indisponible (%s)", type(exc).__name__)
    library.sync_file(doc.fichier)
    for indexer in (semantic.index_name, voiceprint.index_name):
        try:
            indexer(doc.fichier.name)
        except Exception as exc:  # noqa: BLE001 — le Markdown reste intact
            _LOG.warning("Indexation du transcript indisponible (%s)", type(exc).__name__)
    return {"name": doc.fichier.name, **{k: doc.meta[k] for k in ("meeting_id", "project_id") if k in doc.meta}}


def executer(destination: Path, options: OptionsRelanceVoix, reprise: PointsReprise, progres: Callable) -> dict:
    try:
        return _executer(destination, options, reprise, progres)
    finally:
        with suppress(FileNotFoundError):
            shutil.rmtree(reprise.dossier / _AUDIO_TEMPORAIRE)


def _executer(destination: Path, options: OptionsRelanceVoix, reprise: PointsReprise, progres: Callable) -> dict:
    doc = lire(destination / options.nom_transcript)
    if doc.meta.get("id") != options.document_id:
        raise RelanceVoixRefusee("changed", "Le transcript a changé depuis le dépôt.")
    if doc.meta.get("interrupted"):
        raise RelanceVoixRefusee("interrupted", "Ce transcript est provisoire.")
    voix = reprise.lire("locuteurs", _LocuteursRelance)
    if doc.meta.get("diarization"):
        return _finaliser(doc, voix)
    if doc.empreinte() != options.empreinte_document:
        raise RelanceVoixRefusee("changed", "Le transcript a changé depuis le dépôt.")

    try:
        audio, lignes = verifier(doc)
        if voix is None:
            progres(0.05, messages.diarisation())
            voix = _calculer(audio, lignes, doc, reprise, progres)
            reprise.ecrire("locuteurs", voix)
    except (OSError, media.MediaError, RelanceVoixRefusee) as exc:
        refus = exc if isinstance(exc, RelanceVoixRefusee) else RelanceVoixRefusee(
            "failed", "La séparation des voix a échoué.")
        _ecrire(doc, {**doc.meta, "diarization_error": str(refus)}, doc.corps)
        raise refus from None

    progres(0.85, messages.ecriture_markdown())
    corps = _corps_etiquete(doc.corps, lignes, voix)
    meta = {**doc.meta, "diarization": True,
            "n_speakers": len({s.speaker for s in voix.texte.segments if s.speaker})}
    meta.pop("diarization_error", None)
    pipeline = dict(meta.get("pipeline") or {})
    pipeline.pop("fingerprint", None)
    trace_diarisation = {
        "enabled": True, "model": diarization.DIARIZATION_MODEL,
        "speaker_count_constraint": "auto", "merge_version": voix.version_fusion,
        "source": "written_timestamps",
    }
    if voix.petits_locuteurs_retires:
        trace_diarisation["small_speakers_removed"] = list(voix.petits_locuteurs_retires)
    pipeline["diarization"] = trace_diarisation
    meta["pipeline"] = provenance._seal(pipeline)
    _ecrire(doc, meta, corps)
    return _finaliser(doc, voix)
