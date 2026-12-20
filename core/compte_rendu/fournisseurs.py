"""Appels au modèle et reprise sur une coupure du serveur local.

Fournisseurs : `local:<id>` (serveur compatible OpenAI, LM Studio), `ollama:<nom>`, Anthropic et OpenAI
(alias `haiku`, `gpt`, `gpt-sol`), Mistral (`mistral:<id>`, alias `ministral`) et OVHcloud AI Endpoints
(`ovh:<id>`). Chaque fournisseur reçoit le schéma dans le format de son API.

La reprise s'applique au fournisseur `local:` (LM Studio ou tout serveur compatible OpenAI).
L'API native d'Ollama utilise un autre endpoint de contrôle.
  - connexion impossible ou coupée, ou erreur HTTP après plus de `seuil_coupure_s` secondes d'appel, ou
    erreur 5xx : on attend `attente_reprise_s`, puis on interroge `GET <url_local>/models` ;
      · le serveur ne répond pas                 → ServeurInjoignable
      · il répond, mais sans le modèle demandé    → ModeleNonCharge (moteur tué, service relancé à vide)
      · il répond avec le modèle                 → un seul nouvel essai ; s'il échoue → MoteurInterrompu
  - erreur HTTP immédiate (moins de `seuil_coupure_s` s, statut < 500) : une vraie erreur de requête,
    RequeteRefusee, sans nouvel essai ;
  - délai dépassé : DelaiDepasse, sans nouvel essai ;
  - sortie tronquée : jamais de nouvel essai (voir `contrat.revalider`).

Fournisseurs en ligne : aucun nouvel essai automatique. Une requête coupée a pu être facturée.

Quota (HTTP 429, tout fournisseur) : `QuotaAtteint` tout de suite, sans nouvel essai automatique, avec un message
qui dit d'attendre puis de relancer, ou de changer de modèle. Le délai annoncé par `Retry-After` est gardé dans
les détails quand il est lisible en secondes. Le réessai automatique sur quota reste réservé aux fournisseurs
nommés de l'application (règle gardée par un test d'intégration).

Contrôle avant envoi : `appeler(..., avant_envoi=f)` appelle `f(fournisseur, sort)` avant toute requête,
`sort` valant `sort_de_la_machine(...)`. L'application y branche la règle de sensibilité et la garde
ultra-confidentielle ; une exception levée par `f` empêche tout envoi.
"""
from __future__ import annotations

import ipaddress
import os
import time
from dataclasses import dataclass, replace
from typing import Callable, Mapping, Optional

import httpx

from .contrat import Gabarit, Projet, schema_json
from .erreurs import (CleAbsente, DelaiDepasse, EffortNonPermis, ModeleInconnu, ModeleNonCharge,
                      MoteurInterrompu, QuotaAtteint, RequeteRefusee, ServeurInjoignable)

ALIAS = {"haiku": "claude-haiku-5-5", "gpt": "gpt-6-luna", "gpt-sol": "gpt-6.2-sol",
         "ministral": "mistral:ministral-14b-2512"}
# Dollars par million de jetons (entrée, sortie), tarifs publics relevés le 05/12/2026.
# Haiku 5.5 : au-delà de 100 000 jetons d'entrée, 0,50 / 2,50. OpenAI : au-delà de 272 000, le double.
PRIX = {"claude-haiku-5-5": (0.10, 0.50, 100_000, 0.50, 2.50),
        "gpt-6-luna": (0.10, 0.50, 272_000, 0.20, 0.75),
        "gpt-6.2-sol": (2.00, 10.00, 272_000, 4.00, 15.00),
        "gpt-6.1-sol": (2.00, 10.00, 272_000, 4.00, 15.00),
        # Ministral 3 (14B) : 0,20 / 0,20, sans palier, relevé le 13/12/2026 sur docs.mistral.ai/inference/pricing
        # (l'inférence régionale ajoute 10 %, non comptés ici).
        "ministral-14b-2512": (0.20, 0.20, 10**12, 0.20, 0.20)}
# OVHcloud AI Endpoints : aucun prix inscrit. Le catalogue n'a pas pu être relevé modèle par modèle le 13/12/2026 ;
# le coût reste donc inconnu (None) plutôt que deviné. Les prix d'OVH sont en euros.

URL_MISTRAL = "https://api.mistral.ai/v1/chat/completions"
URL_OVH = "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1/chat/completions"
# Noms des variables de clé, ceux des documentations des services (OVH : guide « Getting started »).
CLES = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "mistral": "MISTRAL_API_KEY",
        "ovh": "OVH_AI_ENDPOINTS_ACCESS_TOKEN"}
EN_LIGNE = frozenset(CLES)
LIBELLES = {"anthropic": "Anthropic", "openai": "OpenAI", "mistral": "Mistral", "ovh": "OVHcloud AI Endpoints",
            "local": "le serveur local", "ollama": "Ollama"}

MODELE_DEFAUT = "local:q27"
# Une sortie tronquée coûte un appel entier, sans nouvel essai.
MAX_SORTIE_LOCAL = 8000
MAX_SORTIE_EN_LIGNE = 16000


@dataclass(frozen=True)
class Reglages:
    modele: Optional[str] = None
    max_sortie: Optional[int] = None
    effort: Optional[str] = None            # none | low | medium | high ; None : rien n'est envoyé
    url_local: str = "http://127.0.0.1:1235/v1"
    url_ollama: str = "http://127.0.0.1:11434"  # API native d'Ollama
    contexte: int = 98304                   # num_ctx d'Ollama
    delai: float = 3600                     # secondes d'attente de la réponse
    attente_reprise_s: float = 30           # pause avant de contrôler le serveur local après une coupure
    seuil_coupure_s: float = 30             # une erreur HTTP plus tardive est une coupure du moteur, pas un refus


def resoudre(modele: str) -> tuple[str, str]:
    m = ALIAS.get(modele, modele)
    if m.startswith("claude-"):
        return "anthropic", m
    if m.startswith("gpt-"):
        return "openai", m
    if m.startswith("local:"):
        return "local", m[6:]
    if m.startswith("ollama:"):
        return "ollama", m[7:]
    for prefixe in ("anthropic:", "openai:", "mistral:", "ovh:"):
        if m.startswith(prefixe) and len(m) > len(prefixe):
            return prefixe[:-1], m[len(prefixe):]
    raise ModeleInconnu(f"modèle inconnu : {modele} (local:<id>, ollama:<nom>, anthropic:<id>, openai:<id>, "
                        "mistral:<id>, ovh:<id>, haiku, gpt, "
                        "gpt-sol, ministral, claude-…, gpt-…)", modele=modele)


def _hote_local(url: str) -> bool:
    try:
        hote = httpx.URL(url).host
    except (httpx.InvalidURL, TypeError, ValueError):
        return False
    if not hote:
        return False
    if hote == "localhost":
        return True
    try:
        return ipaddress.ip_address(hote).is_loopback
    except ValueError:
        return False


def sort_de_la_machine(fournisseur: str, reglages: Reglages) -> bool:
    """Le texte quitte-t-il la machine ? Vrai pour tout fournisseur en ligne, et pour un serveur `local:` ou
    Ollama dont l'adresse n'est pas une boucle locale. Une adresse illisible compte comme sortante."""
    if fournisseur in EN_LIGNE:
        return True
    return not _hote_local(reglages.url_local if fournisseur == "local" else reglages.url_ollama)


def reglages_effectifs(reglages: Optional[Reglages], projet: Optional[Projet]) -> Reglages:
    """Priorité : réglage explicite, puis `projet.modeles`, puis défaut de la chaîne."""
    r = reglages or Reglages()
    pm = projet.modeles if projet else None
    modele = r.modele or (pm.defaut if pm else None) or MODELE_DEFAUT
    effort = r.effort if r.effort is not None else (pm.effort if pm else None)
    max_sortie = r.max_sortie or (pm.max_sortie if pm else None)
    if max_sortie is None:
        max_sortie = MAX_SORTIE_LOCAL if resoudre(modele)[0] in ("local", "ollama") else MAX_SORTIE_EN_LIGNE
    return replace(r, modele=modele, effort=effort, max_sortie=max_sortie)


def cout(mid: str, entree: Optional[int], sortie: Optional[int]) -> Optional[float]:
    if mid not in PRIX or entree is None or sortie is None:
        return None
    pe, ps, seuil, pe2, ps2 = PRIX[mid]
    if entree > seuil:
        pe, ps = pe2, ps2
    return round(entree * pe / 1e6 + sortie * ps / 1e6, 5)


def cle(nom: str, env: Optional[Mapping[str, str]] = None) -> str:
    v = (env if env is not None else os.environ).get(nom, "").strip()
    if not v:
        raise CleAbsente(f"{nom} absente de l'environnement (charger le .env avant de lancer ; la clé n'est jamais "
                         "lue ailleurs)", variable=nom)
    return v


def _secondes(entete: Optional[str]) -> Optional[float]:
    """`Retry-After` en secondes, ou None (absent, date HTTP, texte, négatif)."""
    try:
        v = float(str(entete).strip())
    except (TypeError, ValueError):
        return None
    return v if v >= 0 and v != float("inf") else None


def _refus(r: httpx.Response, **details) -> RequeteRefusee:
    # Un fournisseur peut renvoyer le corps de la requête et ses identifiants.
    return RequeteRefusee(f"le fournisseur a répondu avec le statut HTTP {r.status_code}",
                          statut=r.status_code, **details)


class _Envoi:
    """Un POST avec la politique de coupure et de nouvel essai décrite en tête du module."""

    def __init__(self, client: httpx.Client, reglages: Reglages, local: bool, mid: str,
                 dormir: Callable[[float], None], fournisseur: str = "",
                 avant_envoi: Optional[Callable[[str, bool], None]] = None):
        self.client, self.r, self.local, self.mid, self.dormir = client, reglages, local, mid, dormir
        self.fournisseur = fournisseur
        self.avant_envoi = avant_envoi
        self.essais = 0

    def _poster(self, url: str, corps: dict, entetes: dict):
        """Renvoie (réponse ou None, exception de transport ou None, durée)."""
        if self.essais and self.avant_envoi is not None:
            self.avant_envoi(self.fournisseur, sort_de_la_machine(self.fournisseur, self.r))
        t0 = time.monotonic()
        self.essais += 1
        try:
            return self.client.post(url, json=corps, headers=entetes, timeout=self.r.delai), None, time.monotonic() - t0
        except httpx.ConnectTimeout as e:      # sous-classe de TimeoutException, mais c'est un serveur absent
            return None, e, time.monotonic() - t0
        except httpx.TimeoutException:
            raise DelaiDepasse(f"aucune réponse en {self.r.delai:.0f} s ; pas de nouvel essai",
                               delai=self.r.delai) from None
        except httpx.TransportError as e:      # ConnectError, ReadError, RemoteProtocolError, WriteError…
            return None, e, time.monotonic() - t0

    def _coupure(self, rep: Optional[httpx.Response], duree: float) -> bool:
        return rep is None or rep.status_code >= 500 or duree > self.r.seuil_coupure_s

    def _controler_serveur(self) -> None:
        url = self.r.url_local.rstrip("/") + "/models"
        try:
            rep = self.client.get(url, timeout=10)
            ids = [m.get("id") for m in rep.json().get("data", [])] if rep.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            raise ServeurInjoignable("serveur local injoignable après une coupure",
                                     essais=self.essais) from None
        if ids is None:
            raise ServeurInjoignable(f"serveur local en erreur après une coupure (HTTP {rep.status_code})",
                                     statut=rep.status_code, essais=self.essais)
        if self.mid not in ids:
            raise ModeleNonCharge("le serveur local répond, mais le modèle n'est plus chargé ; "
                                  "le recharger, par exemple avec `lms load`", essais=self.essais)

    def envoyer(self, url: str, corps: dict, entetes: dict,
                sans_motif: Optional[Callable[[], dict]] = None) -> httpx.Response:
        rep, exc, duree = self._poster(url, corps, entetes)
        if sans_motif and rep is not None and rep.status_code == 400 and "pattern" in rep.text:
            # Le fournisseur refuse le motif hh:mm:ss du schéma : on le retire, Pydantic le revérifie au retour.
            corps = sans_motif()
            rep, exc, duree = self._poster(url, corps, entetes)
        if rep is not None and rep.status_code == 200:
            return rep
        if rep is not None and rep.status_code == 429:
            libelle = LIBELLES.get(self.fournisseur, self.fournisseur)
            raise QuotaAtteint(f"quota atteint chez {libelle} : attendre un moment puis relancer, ou choisir un "
                               "autre modèle", statut=429, essais=self.essais,
                               attente_annoncee_s=_secondes(rep.headers.get("retry-after")))
        if not self.local or not self._coupure(rep, duree):
            if rep is None:
                raise ServeurInjoignable("connexion au fournisseur impossible ou coupée",
                                         essais=self.essais)
            raise _refus(rep, essais=self.essais)
        # Serveur local, coupure : contrôle, puis un seul nouvel essai.
        self.dormir(self.r.attente_reprise_s)
        self._controler_serveur()
        premiere = f"statut {rep.status_code}" if rep is not None else f"{type(exc).__name__}"
        rep2, exc2, _ = self._poster(url, corps, entetes)
        if rep2 is not None and rep2.status_code == 200:
            return rep2
        seconde = f"statut {rep2.status_code}" if rep2 is not None else type(exc2).__name__
        raise MoteurInterrompu(f"le serveur local a coupé l'appel deux fois ({premiere}, puis {seconde}) ; "
                               "aucun autre essai", essais=self.essais, premiere=premiere, seconde=seconde)


def appeler(fournisseur: str, mid: str, systeme: str, transcript: str, g: Gabarit, reglages: Reglages,
            client: Optional[httpx.Client] = None, env: Optional[Mapping[str, str]] = None,
            dormir: Callable[[float], None] = time.sleep,
            avant_envoi: Optional[Callable[[str, bool], None]] = None) -> tuple[str, dict]:
    """Un appel. Renvoie (texte JSON brut, mesure). `client` et `dormir` sont injectables pour les tests.
    `avant_envoi(fournisseur, sort)` est appelé avant toute requête (voir l'en-tête du module)."""
    a = reglages
    if a.effort == "none" and fournisseur != "local":
        raise EffortNonPermis("l'effort « none » ne vaut que pour un serveur local (LM Studio)",
                              fournisseur=fournisseur)
    if a.effort and fournisseur in ("mistral", "ovh"):
        raise EffortNonPermis(f"l'effort de réflexion ne s'envoie pas à {LIBELLES[fournisseur]} ; le retirer des "
                              "réglages du projet", fournisseur=fournisseur)
    if fournisseur in EN_LIGNE:
        cle_api = cle(CLES[fournisseur], env)   # avant tout envoi : une clé absente n'ouvre aucune connexion
    if avant_envoi is not None:
        avant_envoi(fournisseur, sort_de_la_machine(fournisseur, a))
    propre = client is None
    client = client or httpx.Client(trust_env=fournisseur not in ("local", "ollama"))
    t0 = time.time()
    try:
        envoi = _Envoi(client, a, fournisseur == "local", mid, dormir, fournisseur, avant_envoi)
        if fournisseur == "anthropic":
            corps = {"model": mid, "max_tokens": a.max_sortie, "system": systeme,
                     "messages": [{"role": "user", "content": transcript}],
                     # Le motif hh:mm:ss n'est pas garanti côté Anthropic : il est retiré du schéma envoyé
                     # et revérifié par Pydantic au retour. Pas de température : refusée par Haiku 5.5.
                     "output_config": {"format": {"type": "json_schema", "schema": schema_json(g, motif=False)},
                                       "effort": a.effort or "medium"}}
            entetes = {"x-api-key": cle_api, "anthropic-version": "2026-10-21",
                       "content-type": "application/json"}
            # Le motif est déjà retiré du schéma envoyé : pas de repli « sans motif » ici.
            j = envoi.envoyer("https://api.anthropic.com/v1/messages", corps, entetes).json()
            texte = "".join(b.get("text", "") for b in j.get("content", []) if b.get("type") == "text")
            u = j.get("usage", {})
            m = {"jetons_lus": u.get("input_tokens"), "jetons_produits": u.get("output_tokens"),
                 "fin": j.get("stop_reason"), "modele_reel": j.get("model")}
        elif fournisseur in ("openai", "local", "mistral", "ovh"):
            corps = {"model": mid, "messages": [{"role": "system", "content": systeme},
                                                {"role": "user", "content": transcript}],
                     "response_format": {"type": "json_schema",
                                         "json_schema": {"name": "compte_rendu", "strict": True,
                                                         "schema": schema_json(g)}}}
            if fournisseur == "openai":
                url = "https://api.openai.com/v1/chat/completions"
                entetes = {"Authorization": f"Bearer {cle_api}"}
                vars_env = env if env is not None else os.environ
                for var, h in (("OPENAI_ORG_ID", "OpenAI-Organization"), ("OPENAI_PROJECT_ID", "OpenAI-Project")):
                    if vars_env.get(var):
                        entetes[h] = vars_env[var]
                corps["max_completion_tokens"] = a.max_sortie
                if a.effort:
                    corps["reasoning_effort"] = a.effort
            elif fournisseur == "mistral":
                # Format relevé le 13/12/2026 (docs.mistral.ai, sortie structurée personnalisée et référence de
                # l'API) : `json_schema` avec `name`, `schema`, `strict` ; graine `random_seed` ; `max_tokens`.
                url, entetes = URL_MISTRAL, {"Authorization": f"Bearer {cle_api}"}
                corps.update(temperature=0, random_seed=1, max_tokens=a.max_sortie)
            elif fournisseur == "ovh":
                # Guide « Structured output » d'OVH : `json_schema` avec `name` et `schema`, sans `strict` documenté.
                url, entetes = URL_OVH, {"Authorization": f"Bearer {cle_api}"}
                corps["response_format"]["json_schema"].pop("strict")
                corps.update(temperature=0, max_tokens=a.max_sortie)
            else:  # Serveur local compatible OpenAI.
                url = a.url_local.rstrip("/") + "/chat/completions"
                entetes = {}
                corps.update(temperature=0, seed=1, max_tokens=a.max_sortie, stream=False)
                if a.effort:  # LM Studio : « none » coupe la réflexion (chat_template_kwargs est ignoré)
                    corps["reasoning_effort"] = a.effort

            def sans_motif() -> dict:
                corps["response_format"]["json_schema"]["schema"] = schema_json(g, motif=False)
                return corps

            j = envoi.envoyer(url, corps, entetes, sans_motif).json()
            texte = j["choices"][0]["message"].get("content") or ""
            u = j.get("usage", {})
            m = {"jetons_lus": u.get("prompt_tokens"), "jetons_produits": u.get("completion_tokens"),
                 "jetons_raisonnement": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                 "fin": j["choices"][0].get("finish_reason"), "modele_reel": j.get("model")}
        else:  # API native d'Ollama.
            corps = {"model": mid, "stream": False, "think": False, "keep_alive": "10m", "format": schema_json(g),
                     "messages": [{"role": "system", "content": systeme}, {"role": "user", "content": transcript}],
                     "options": {"num_ctx": a.contexte, "num_predict": a.max_sortie, "temperature": 0, "seed": 1}}
            j = envoi.envoyer(a.url_ollama.rstrip("/") + "/api/chat", corps, {}).json()
            texte = j["message"]["content"]
            m = {"jetons_lus": j.get("prompt_eval_count"), "jetons_produits": j.get("eval_count"),
                 "fin": j.get("done_reason"), "modele_reel": mid,
                 "reflexion_caracteres": len(j["message"].get("thinking") or "")}  # Ollama ne compte pas ces jetons à part
    finally:
        if propre:
            client.close()
    m["temps_s"] = round(time.time() - t0, 1)
    m["cout_dollars"] = cout(mid, m["jetons_lus"], m["jetons_produits"])
    if envoi.essais > 1:
        m["essais"] = envoi.essais
    return texte, m
