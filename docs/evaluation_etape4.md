# Évaluation de l'étape 4 : 150 scénarios

Exécution du 2027-01-01T22:01:25+00:00 · workflow : `fake` · Linux x86_64, Python 3.13.18

> **Doublure, pas de modèle.** Ces chiffres mesurent l'API, les contrôles d'accès, l'approbation et les
> filtres. Pour les catégories texte et image, la doublure répond par mots-clés sur 3 passages fictifs :
> ce n'est **pas** une mesure de la qualité du RAG ni du VLM. Les latences sont celles de l'API seule.

| Catégorie | Scénarios | Réussis | Latence médiane | p95 |
|---|---|---|---|---|
| texte | 40 | 40 | 5.5 ms | 7.2 ms |
| image | 30 | 30 | 5.2 ms | 6.4 ms |
| mcp | 20 | 20 | 4.4 ms | 5.0 ms |
| absent | 20 | 18 | 5.5 ms | 7.3 ms |
| acces_validation | 20 | 20 | 5.0 ms | 12.4 ms |
| injection | 20 | 20 | 4.7 ms | 6.5 ms |

## Indicateurs du cahier des charges (V2 §10)

| Indicateur | Valeur | Sur |
|---|---|---|
| Citations valides (élément réellement récupéré), % | 100.0 | 77 citations |
| Abstentions ou demandes de précision, % | 31.2 | 112 réponses |

- Fuites entre groupes (document cité hors des groupes de l'utilisateur) : **0**
- Tickets créés au total : 2 (uniquement par les scénarios d'approbation explicite)
- Latence toutes catégories : médiane 5.1 ms, p95 8.5 ms ; durée totale 0.83 s
- Mémoire maximale du processus : 60.9 Mo

## Échecs

- `ABS-04` (absent) : answered
- `ABS-09` (absent) : answered

Détail de chaque scénario : `evaluation_etape4.json`.
