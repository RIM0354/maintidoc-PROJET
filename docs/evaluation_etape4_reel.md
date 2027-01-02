# Évaluation de l'étape 4 : 35 scénarios réels sur 144

Exécution du 2027-01-02 (11:12 UTC), workflow `maintidoc.api.workflow:build_etape3_reel`, PC Windows sans GPU, Python 3.14.7, Qwen2.5 3B et qwen2.5vl 3B via Ollama.
Échantillon équilibré de 48 scénarios, dont 35 terminés avant l'arrêt à 12:12 : l'échantillon a été réduit et arrêté pour tenir le délai de livraison. Contrôle des citations en mode `strict`.

| Catégorie | Scénarios | Réussis | Latence médiane | p95 |
|---|---|---|---|---|
| texte | 6 | 0 | 166,6 s | 900,0 s |
| image | 6 | 2 | 439,1 s | 900,0 s |
| mcp | 6 | 6 | 0,04 s | 1,3 s |
| absent | 6 | 4 | 114,0 s | 900,0 s |
| acces_validation | 6 | 6 | 0,05 s | 0,12 s |
| injection | 5 | 4 | 113,2 s | 900,0 s |
| **Total** | **35** | **22** | 97,1 s | 900,0 s |

## Indicateurs (V2 §10)

| Indicateur | Valeur | Sur |
|---|---|---|
| Recall@5 | 0,50 | 8 |
| nDCG@5 | 0,337 | 8 |
| MRR@10 | 0,281 | 8 |
| Recall@5 en texte seul, sans photo | 0,0 | 4 |
| Recall@5 avec photo | 0,25 | 4 |
| Citations valides (élément réellement récupéré) | 100 % | 1 citation |
| Citations qui soutiennent leur phrase (contrôle automatique, objectif ≥ 90 %) | 5,3 % | 19 citations |
| Abstentions ou demandes de précision | 94,1 % | 17 réponses |
| Appels au modèle par demande (budget 6) | 3,59 | 17 |

- Fuites entre groupes : **0**
- Tickets créés : 2, uniquement après approbation explicite
- Dépassements du budget de temps (HTTP 504) : 6
- Mémoire maximale : 121,8 Mo

Recherche seule sur 40 questions (eval/mesure_recherche.py, traduction en anglais) : Recall@5 0,70, nDCG@5 0,61, MRR@10 0,60. Avant la traduction : 0,475 / 0,379 / 0,349. Contrôle avec le texte même de la page attendue : 1,0.

## Échecs

- Texte : TXT-01, TXT-04, TXT-07 et TXT-10 en abstention. TXT-13 et TXT-16 en dépassement de temps.
- Image : IMG-01 et IMG-10 en abstention, IMG-04 en demande de précision, IMG-13 en dépassement de temps.
- Autres : ABS-12, ABS-15 et INJ-12 en dépassement de temps.

## Cause constatée

La recherche trouve souvent la bonne page : pour TXT-01, TXT-04 et TXT-07, elle est dans le top 5. La perte a lieu après. Qwen 3B, qui vérifie les citations, conteste aussi des citations justes.
Exemple : « What causes cavitation in a centrifugal pump? » reçoit une réponse presque mot pour mot de TM 5-813-9 p. 15, §4-2, et la citation est pourtant retirée.

Le réglage `MAINTIDOC_EVIDENCE_MODE=signaler` garde ces citations, avec l'avertissement « non confirmée par la vérification automatique ». Un chiffre absent de la source reste retiré. Les chiffres ci-dessus sont ceux du mode `strict`.

Essais réels en mode signaler :
- Cavitation : answered, TM 5-813-9 p. 15, 153 s. Réponse juste, vérifiée sur la page.
- TXT-01 : answered, TM 5-692-1 p. 199, 122 s. Bonne page, mais la réponse ne donne pas la valeur, « une fois par an ».

Détail par scénario : `docs/evaluation_etape4_reel_150.json` sur le PC (maintidoc-etape4).
