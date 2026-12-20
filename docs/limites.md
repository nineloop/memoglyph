# Limites connues

Ce que Memoglyph ne fait pas, ou pas encore, ou peut mal faire.

- Les citations sont des repères pour vérifier la transcription et l'audio, pas des preuves. Le contrôle confirme qu'un extrait figure tel quel dans la transcription au timestamp annoncé ; mais la transcription peut se tromper (un mot ou un chiffre mal entendu, une voix attribuée à la mauvaise personne), et un modèle peut tirer d'un extrait ce qu'il ne dit pas. Cliquez sur la citation, écoutez l'audio, et vérifiez ce qui compte avant de vous y fier. Le profil LLM aide au choix du gabarit mais n'est jamais remis au générateur comme parole source. Une relecture humaine reste nécessaire pour les inférences importantes. Les anciens comptes-rendus ne sont pas modifiés ni déclarés vérifiés rétroactivement.
- Un montant à décimales peut perdre sa virgule à la transcription : Whisper écrit « 1250 » pour « douze cinquante ». Le texte ne permet pas de le voir, puisque le chiffre est bien dans la citation : écoutez la citation d'un montant avant de vous y fier (mesure dans [docs/ecl.md](ecl.md), « La transcription et les chiffres »).
- En détection automatique, une transcription locale (Whisper) détecte la langue sur jusqu'à 30 s de parole repérée dans les dix premières minutes, sans le silence ni le bruit du début : un début silencieux ne la fait plus basculer en anglais. Avec moins de 15 s de parole, la langue retenue dans votre compte sert de dernier recours ; sans elle, la langue devinée est dite « non confirmée » dans le suivi du traitement et dans la provenance. Le repérage de la parole lit seulement le signal (la voix a une hauteur, le bruit n'en a pas) et peut se tromper sur un bruit de salle très chargé ; un bruit de fond voisé (murmure, voix lointaine) peut aussi être compté comme parole : pour une réunion qui compte, choisissez la langue dans Transcrire, ou retenez-la dans votre compte pour les captures du compagnon. Avec Mistral Voxtral, la langue est détectée par Mistral, sans cette garde.
- Une boucle de répétition de Whisper est re-décodée une fois ; si elle persiste, elle est repliée avec sa marque et signalée en réserve dans la réunion.
- La rédaction structurée remplace le découpage Map-Reduce de l'ancienne chaîne. Si le transcript dépasse la limite de contexte, l’application signale le refus et peut proposer un service en ligne configuré, selon la sensibilité de la réunion.
- Une réunion avec beaucoup de voix peut être sur-segmentée si aucune borne de locuteurs n'est renseignée. La réunion signale les voix à refaire quand la séparation échoue.
- Deux anciens transcripts n'ont plus leur média original et ne peuvent donc pas recevoir rétroactivement une archive FLAC fidèle.

---

[Retour au README](../README.fr.md)
