# Smoke manuel de release — checklist vivante

**But :** vérifier, à la main dans l'interface réelle, qu'un utilisateur peut
aller de zéro à un résultat **avant chaque release**. Cette checklist complète
les tests automatisés ; elle couvre ce qu'ils ne voient pas : l'**expérience UI**
et le **démarrage à froid** (là où vit le défaut le plus grave).

> **Vivant :** cocher les cases pour la release en cours, consigner le passage
> dans le *Journal des passages* en bas, puis remettre les cases à blanc (ou
> dupliquer le bloc) pour la release suivante. Un scénario qui échoue **bloque
> la release** ou est explicitement accepté avec une note.

## Couverture automatisée (à lancer AUSSI)

| Porte | Ce qu'elle prouve | Commande |
|---|---|---|
| `make test-ml` | pipeline réel (vrais médias/modèles) — porte manuelle, hors CI | `make test-ml` |

Ces tests passent par le code et l'**endpoint**, pas par l'UI. Le smoke manuel
ci-dessous teste l'**interface** et le **premier usage**, invisibles pour eux.

## Préparer un environnement FROID (indispensable pour le scénario 0)

Utiliser une installation de recette, sans données personnelles et avec son propre cache.
Un cache vide permet de vérifier le premier téléchargement de transcription.

```bash
# Depuis le dossier de l'installation de recette
export HF_HOME="$(mktemp -d "$PWD/cache-hf-smoke.XXXXXX")"
```

Utiliser le `.env` de la recette, sans clé de fournisseur ni `HF_TOKEN` pour voir
les états indisponibles. Lancer `./start.sh` dans le même terminal. Le cache habituel
reste disponible aux autres installations. Pour l’essai de rédaction locale,
préparer Inkling dans le cache de la recette selon le [guide d’installation](installation.md#premier-usage--modèles).

---

## Scénarios

Légende : **✅** attendu · **❌** signal d'échec · *Auto* = aussi couvert par un test automatisé.

### 0. Démarrage à FROID — premier téléchargement de modèles
*Précondition : cache HF vide (voir ci-dessus).*
- [ ] Lancer `./start.sh`, ouvrir l'URL affichée.
- [ ] Importer un média d’au moins trois minutes dans **Transcrire** et lancer la transcription.
- **✅** Une étape/état **explicite** dit qu'un modèle se **télécharge/charge**
  (texte et/ou progression), pas seulement une barre à 11 %.
- **❌** Barre figée vers 11 %, une mention de transcription sans autre signal
  pendant des minutes (indiscernable d'un blocage).
- *Non automatisé — manuel obligatoire.*

### 1. Créer un projet
- [ ] Trouver et utiliser l'affordance de création de projet.
- **✅** Le projet apparaît dans le panneau des projets de la Bibliothèque (« Nouveau projet »)
  et peut être consulté d'un clic ; il n'est choisi comme destination d'une transcription
  que dans **Transcrire** (champ « Ranger dans »).
- **❌** Aucune affordance visible de création.

### 2. Importer un média
- [ ] Déposer un audio ou une vidéo d’au moins trois minutes dans **Transcrire**.
- **✅** Les réglages du traitement (à gauche) et le fichier source (à droite) apparaissent,
  « Lancer la transcription » est actif. Les réglages de langue parlée et de sensibilité
  sont compréhensibles. Un prérequis manquant pour les voix est indiqué avant le dépôt.
- **❌** Rejet silencieux d'un fichier valide ; option cochable qui mène à une
  impasse. *Auto (import).*

### 3. Attendre la transcription
- [ ] Suivre la préparation, la transcription, la séparation des voix et la finalisation.
- **✅** Les étapes avancent jusqu'à « done » ; « Voir la réunion » apparaît. Le traitement
  reste visible depuis n'importe quel écran (indicateur de la barre haute, panneau
  « Traitements », lien « Suivre » de la confirmation « Rangé dans … »).
- **❌** Blocage apparent sans retour d'étape ; **le transcript survit** même si
  une étape d'enrichissement échoue. *Auto (API).*

### 4. Générer un compte-rendu
- [ ] Quand Inkling est en cache, ouvrir la réunion une fois le transcript prêt, puis choisir **Rédiger → En local**.
- **✅** Le CR s'affiche avec citations et réserves visibles.
- **❌** HTTP 503 / erreur brute ; « modèle introuvable » sur un simple
  téléchargement lent. *Auto (API).*

### 4 bis. Régénérer un compte-rendu avec un autre modèle
- [ ] Dans l'onglet Compte-rendu d'une réunion, « Régénérer », choisir « En local » ou un service en ligne prêt.
- **✅** Le lieu de rédaction est affiché et les choix indisponibles sont expliqués.
  Une réunion ultra-confidentielle sans autorisation bloque l’envoi en ligne.
  Le traitement se suit dans l’indicateur et la nouvelle version s’ajoute à l’ancienne.
- **❌** Le choix change le fournisseur par défaut des envois suivants ; une version
  écrasée. *Auto (API et interface).*

### 5. Rechercher une citation
- [ ] Chercher un terme connu du transcript (mode intelligent, puis exact).
- **✅** Résultats groupés par réunion, clic ouvre au bon timestamp.
- **❌** Résultat vide inexpliqué (sémantique en panne muette) ;
  erreur opaque. *Auto (API).*

### 6. Poser une question RAG
- [ ] Poser une question (portée projet), puis élargir à tous les projets.
- **✅** Réponse avec sources ; la note de portée correspond au fournisseur réel.
- **❌** « modèle local » affiché en mode cloud ; question soumise
  puis échec brut sans LLM. *Auto (API).*

### 7. Supprimer (archiver)
- [ ] Archiver un transcript ou un CR, confirmer.
- **✅** L'élément part dans la **Corbeille** (onglet de la **Maintenance**, sous « Plus »).
- **❌** La confirmation promet la récupération ailleurs que dans la Corbeille.

### 8. Restaurer
- [ ] Restaurer depuis la Corbeille.
- **✅** L'élément revient en Bibliothèque, réindexé, sans doublon.
- **❌** Perte / doublon. *Auto (API).*

### 9. Chemins d'erreur volontaires
- [ ] Cloud sans clé ; deux tâches lourdes en même temps (429) ; LLM non prêt.
- **✅** Messages **actionnables** disant quoi faire (pas de « HTTP 503 : … »
  brut, pas de conseil mort).
- **❌** Erreur HTTP brute affichée telle quelle ; conseil pointant
  vers Ollama / un champ Maintenance inexistant.
- *Non automatisé — manuel obligatoire.*

---

## Journal des passages

| Date | Version / commit | Environnement | Résultat | Notes |
|---|---|---|---|---|
| _à remplir_ | | froid / chaud | ✅ / ❌ / accepté | |
| 2026-12-20 | v1.4.0 / `0ec83a5` | Chaud | Accepté | La recette de mise à jour tient lieu de smoke. Le seul changement de l’interface depuis ce commit est le libellé « Transcrire ». Les autres retouches du code portent sur des commentaires. Démarrage à froid non rejoué. |

> Renseigner une ligne à chaque passage. Un ❌ non accepté bloque la release.
