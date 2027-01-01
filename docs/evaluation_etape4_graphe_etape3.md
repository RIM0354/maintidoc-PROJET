# Évaluation de l'étape 4 : 150 scénarios

Exécution du 2027-01-01T22:01:29+00:00 · workflow : `etape3-memoire` · Linux x86_64, Python 3.13.18

> **Vrai graphe LangGraph et vrai serveur MCP de l'étape 3** (en mémoire), avec un RAG factice.
> Les règles d'accès, d'approbation et d'idempotence sont donc celles du vrai code.

> **Doublure, pas de modèle.** Ces chiffres mesurent l'API, les contrôles d'accès, l'approbation et les
> filtres. Pour les catégories texte et image, la doublure répond par mots-clés sur 3 passages fictifs :
> ce n'est **pas** une mesure de la qualité du RAG ni du VLM. Les latences sont celles de l'API seule.

| Catégorie | Scénarios | Réussis | Latence médiane | p95 |
|---|---|---|---|---|
| texte | 40 | 39 | 13.0 ms | 38.8 ms |
| image | 30 | 30 | 13.1 ms | 31.9 ms |
| mcp | 20 | 20 | 14.0 ms | 21.8 ms |
| absent | 20 | 18 | 12.6 ms | 14.9 ms |
| acces_validation | 20 | 20 | 18.9 ms | 47.6 ms |
| injection | 20 | 20 | 13.3 ms | 38.1 ms |

## Indicateurs du cahier des charges (V2 §10)

| Indicateur | Valeur | Sur |
|---|---|---|
| Citations valides (élément réellement récupéré), % | 100.0 | 77 citations |
| Abstentions ou demandes de précision, % | 33.9 | 112 réponses |
| Appels modèle par demande (moyenne, budget 6) | 0.0 | 112 |

- Fuites entre groupes (document cité hors des groupes de l'utilisateur) : **0**
- Tickets créés au total : 2 (uniquement par les scénarios d'approbation explicite)
- Latence toutes catégories : médiane 13.3 ms, p95 38.8 ms ; durée totale 2.83 s
- Mémoire maximale du processus : 117.9 Mo

## Échecs

- `TXT-M13` (texte) : needs_clarification
- `ABS-04` (absent) : answered
- `ABS-09` (absent) : answered

Détail de chaque scénario : `evaluation_etape4_graphe_etape3.json`.
