"""Moteur local du compte rendu : Inkling chargé par mlx-vlm DANS le processus.

Pourquoi pas `mlx_lm.server` (`core/llm_mlx.py`) : mlx-lm ne charge pas l'architecture
`inkling2_loop`, et son serveur n'impose pas le schéma JSON. mlx-vlm (0.8.1 au moins) charge
Inkling et impose le schéma par llguidance. Le modèle vit dans le processus : aucun port, aucun
sous-processus, et le texte ne quitte pas la machine.

Trois gestes, chacun couvert par un test :
1. **Tokenizer déballé.** Depuis mlx-vlm 0.8.2, le processeur d'Inkling enveloppe le tokenizer rapide
   (`_Inkling2Tokenizer`). `llguidance.hf.from_tokenizer` exige un `PreTrainedTokenizerFast` et refuse
   l'enveloppe. On lui passe le tokenizer qu'elle contient (`tokenizer_pour_llguidance`).
2. **En-tête de réponse.** Le gabarit de conversation d'Inkling n'ouvre pas la réponse. Avec la grammaire
   dès le premier jeton, le modèle ne peut pas écrire cet en-tête et la sortie dégénère. Quand la
   réflexion est coupée, l'invite se termine donc par `ENTETE_REPONSE` (`invite`).
3. **Déchargement.** `unload()` rend les poids, le cache de MLX et le tokenizer de llguidance. Le compte
   rendu l'appelle à sa fin, même en échec, avant qu'une transcription ne charge pyannote.

Rien n'est importé de mlx-vlm, de MLX ni de llguidance à l'import de ce module : la façade construit
ses moteurs à l'import (`core/llm.py`), et la suite de tests ne doit pas payer un runtime ML.
"""

from __future__ import annotations

import gc
import json
import threading
import time
from pathlib import Path
from typing import Any, Optional

from . import config
from .llm_base import LLMError, LLMMalformedOutputError, retirer_enveloppe_markdown

__all__ = ["ENTETE_REPONSE", "InklingEngine", "InklingError", "invite", "tokenizer_pour_llguidance"]

# Ce qu'Inkling écrit de lui-même en tête de sa réponse quand il ne réfléchit pas.
ENTETE_REPONSE = "<|message_model|><|content_text|>"
# Les valeurs de l'effort qui coupent la réflexion, comme le serveur de mlx-vlm 0.8.3.
EFFORTS_COUPES = frozenset({"none", "off", "disabled", "false", "0"})


class InklingError(LLMError):
    """Panne du moteur Inkling : paquet absent, modèle introuvable, autre modèle demandé."""


def _est_rapide(tok: object) -> bool:
    try:
        from transformers import PreTrainedTokenizerFast
    except ImportError:  # pragma: no cover - transformers vient avec mlx-vlm
        return False
    return isinstance(tok, PreTrainedTokenizerFast)


def tokenizer_pour_llguidance(processeur: object) -> object:
    """Geste 1 : le tokenizer rapide qu'attend llguidance, sorti de son enveloppe s'il en a une.

    Un tokenizer déjà rapide passe tel quel. Une enveloppe sans tokenizer rapide dedans passe aussi
    telle quelle : llguidance la refusera avec son propre message, plutôt qu'on devine."""
    tok = getattr(processeur, "tokenizer", processeur)
    if _est_rapide(tok):
        return tok
    try:
        dedans = object.__getattribute__(tok, "_tokenizer")
    except AttributeError:
        return tok
    return dedans if _est_rapide(dedans) else tok


def _type_de_modele(config_modele: Any) -> str:
    if isinstance(config_modele, dict):
        return str(config_modele.get("model_type") or "")
    return str(getattr(config_modele, "model_type", "") or "")


def invite(processeur: object, config_modele: Any, systeme: str, utilisateur: str, *,
           effort: str = "none", appliquer=None) -> str:
    """Geste 2 : l'invite rendue par le gabarit d'Inkling, terminée par l'en-tête de réponse quand la
    réflexion est coupée. Mêmes arguments de gabarit que le serveur de mlx-vlm 0.8.3 (requête
    `reasoning_effort: none`). `appliquer` est injectable pour les tests."""
    if appliquer is None:
        from mlx_vlm.prompt_utils import apply_chat_template as appliquer
    coupe = effort.strip().lower() in EFFORTS_COUPES
    messages = [{"role": "system", "content": systeme}, {"role": "user", "content": utilisateur}]
    texte = appliquer(processeur, config_modele, messages, add_generation_prompt=True,
                      enable_thinking=not coupe, reasoning=not coupe,
                      reasoning_effort=effort, reasoning_strength=effort)
    if (coupe and isinstance(texte, str) and _type_de_modele(config_modele).startswith("inkling2")
            and not texte.endswith(ENTETE_REPONSE)):
        texte += ENTETE_REPONSE
    return texte


class InklingEngine:
    """Moteur `inkling` du registre de `core/llm.py`. Un seul modèle, chargé au premier appel."""

    name = "inkling"
    auto_heberge = False
    profil_prudent = True

    def __init__(self, model: Optional[str] = None) -> None:
        self._model = model
        self._modele = None
        self._processeur = None
        self._verrou = threading.RLock()
        self.derniere_mesure: dict[str, Any] = {}

    @property
    def model(self) -> str:
        return self._model or config.INKLING_MODEL

    # ---------- Chargement et déchargement ----------

    def charge(self) -> bool:
        return self._modele is not None

    def _charger(self):
        with self._verrou:
            if self._modele is None:
                try:
                    from mlx_vlm import load
                except ImportError as exc:
                    raise InklingError("mlx-vlm n'est pas installé ; le compte rendu local en a besoin") from exc
                dossier = self._dossier()
                if dossier is None:
                    # Jamais de téléchargement depuis le compte rendu : le modèle s'installe à part, avec accord.
                    raise InklingError(f"Le modèle {self.model!r} n'est pas sur le disque ; aucun téléchargement n'est lancé.")
                t0 = time.monotonic()
                self._modele, self._processeur = load(str(dossier))
                self.derniere_mesure = {"chargement_s": round(time.monotonic() - t0, 1)}
            return self._modele, self._processeur

    def unload(self) -> bool:
        """Geste 3 : rend la mémoire. `False` si rien n'était chargé. Ne lève pas."""
        with self._verrou:
            if self._modele is None:
                return False
            tok = tokenizer_pour_llguidance(self._processeur)
            self._modele = None
            self._processeur = None
            try:
                from mlx_vlm import structured
                structured._llg_tokenizer_cache.pop(id(tok), None)
            except Exception:  # noqa: BLE001 - un cache absent n'empêche pas de rendre le reste
                pass
            del tok
            gc.collect()
            try:
                import mlx.core as mx
                mx.clear_cache()
            except Exception:  # noqa: BLE001
                pass
            return True

    # ---------- Contrat de `core/llm_base.py` ----------

    def _refuser_un_autre_modele(self, model: Optional[str]) -> None:
        if model is not None and model != self.model:
            raise InklingError(f"Le moteur local sert {self.model!r} ; {model!r} a été demandé. "
                               "Changer MEMOGLYPH_INKLING_MODEL plutôt que de servir un autre modèle.")

    def modele_servi(self, model: Optional[str] = None) -> str:
        return self.model

    def _dossier(self) -> Optional[Path]:
        dossier = Path(self.model)
        if dossier.is_dir():
            return dossier.resolve()
        try:
            from huggingface_hub import try_to_load_from_cache
        except ImportError:
            return None
        fichier = try_to_load_from_cache(self.model, "config.json")
        return Path(fichier).parent if isinstance(fichier, str) else None

    def pret_declare(self) -> bool:
        """Paquets présents et modèle sur le disque. Rien n'est chargé."""
        try:
            from importlib.util import find_spec
            if find_spec("mlx_vlm") is None or find_spec("llguidance") is None:
                return False
            return self._dossier() is not None
        except Exception:  # noqa: BLE001 - le contrat interdit de lever
            return False

    def is_available(self, *, api_key: Optional[str] = None) -> bool:
        # Déclaratif seulement : prouver par une génération chargerait 17 Go pour une sonde.
        return self.pret_declare()

    def compter_invite_json(self, systeme: str, utilisateur: str, schema: dict) -> Optional[int]:
        """Jetons de l'invite, par le tokenizer du modèle seul (sans les poids). `None` si indisponible."""
        try:
            dossier = self._dossier()
            if dossier is None:
                return None
            from transformers import AutoTokenizer
            tok = AutoTokenizer.from_pretrained(str(dossier), local_files_only=True, trust_remote_code=False)
            texte = systeme + "\n" + utilisateur + "\n" + json.dumps(schema, ensure_ascii=False)
            return len(tok.encode(texte)) + 64  # marge pour les balises du gabarit et l'en-tête
        except Exception:  # noqa: BLE001 - l'estimation de la chaîne prend le relais
            return None

    def _generer(self, systeme: str, utilisateur: str, *, max_tokens: Optional[int], schema: Optional[dict],
                 temperature: float, seed: Optional[int]):
        modele, processeur = self._charger()
        import mlx.core as mx
        from mlx_vlm import generate
        processeurs = None
        if schema is not None:
            from mlx_vlm.structured import build_json_schema_logits_processor
            processeurs = [build_json_schema_logits_processor(tokenizer_pour_llguidance(processeur), schema)]
        texte = invite(processeur, modele.config, systeme, utilisateur, effort="none")
        if seed is not None:
            mx.random.seed(int(seed))
        mx.reset_peak_memory()
        t0 = time.monotonic()
        r = generate(modele, processeur, texte, max_tokens=max_tokens or config.INKLING_MAX_TOKENS,
                     temperature=temperature, logits_processors=processeurs, enable_thinking=False,
                     prefill_step_size=config.INKLING_PREFILL)
        self.derniere_mesure.update(
            jetons_lus=getattr(r, "prompt_tokens", None), jetons_produits=getattr(r, "generation_tokens", None),
            fin=getattr(r, "finish_reason", None), generation_s=round(time.monotonic() - t0, 1),
            pic_mlx_go=round(mx.get_peak_memory() / 1e9, 2), active_mlx_go=round(mx.get_active_memory() / 1e9, 2),
            cache_mlx_go=round(mx.get_cache_memory() / 1e9, 2) if hasattr(mx, "get_cache_memory") else None)
        return r

    def chat(self, system: str, user: str, *, model: Optional[str] = None, api_key: Optional[str] = None,
             seed: Optional[int] = None) -> str:
        self._refuser_un_autre_modele(model)
        r = self._generer(system, user, max_tokens=None, schema=None, temperature=0.0, seed=seed)
        return (getattr(r, "text", "") or "").strip()

    def chat_json(self, system: str, user: str, *, model: Optional[str] = None, api_key: Optional[str] = None,
                  max_tokens: Optional[int] = None, schema: Optional[dict] = None, retries: int = 2,
                  temperature: float = 0.1, seed: Optional[int] = None) -> dict[str, Any]:
        """Un seul appel, schéma imposé par llguidance. Pas de nouvel essai ici : le compte rendu passe
        `retries=0`, et une sortie coupée au plafond n'est jamais réessayée."""
        self._refuser_un_autre_modele(model)
        r = self._generer(system, user, max_tokens=max_tokens, schema=schema, temperature=temperature, seed=seed)
        brut = getattr(r, "text", "") or ""
        fin = getattr(r, "finish_reason", None)
        try:
            donnees = json.loads(retirer_enveloppe_markdown(brut))
        except json.JSONDecodeError:
            raise LLMMalformedOutputError(
                "La sortie d'Inkling n'est pas un JSON complet" + (" (plafond de jetons atteint)" if fin == "length" else ""),
                brut=brut, finish_reason=fin) from None
        if not isinstance(donnees, dict):
            raise LLMMalformedOutputError("La sortie d'Inkling n'est pas un objet JSON", brut=brut, finish_reason=fin)
        return donnees
