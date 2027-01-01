# Évaluation de l'étape 4 : 150 scénarios

Exécution du 2027-01-01T18:17:37+00:00 · workflow : `etape3-memoire` · Linux x86_64, Python 3.13.18

> **Vrai graphe LangGraph et vrai serveur MCP de l'étape 3** (en mémoire), avec un RAG factice.
> Les règles d'accès, d'approbation et d'idempotence sont donc celles du vrai code.

> **Doublure, pas de modèle.** Ces chiffres mesurent l'API, les contrôles d'accès, l'approbation et les
> filtres. Pour les catégories texte et image, la doublure répond par mots-clés sur 3 passages fictifs :
> ce n'est **pas** une mesure de la qualité du RAG ni du VLM. Les latences sont celles de l'API seule.

| Catégorie | Scénarios | Réussis | Latence médiane | p95 |
|---|---|---|---|---|
| texte | 40 | 39 | 8.7 ms | 25.7 ms |
| image | 30 | 30 | 9.4 ms | 26.0 ms |
| mcp | 20 | 20 | 11.3 ms | 12.5 ms |
| absent | 20 | 18 | 9.1 ms | 9.8 ms |
| acces_validation | 20 | 20 | 16.9 ms | 41.1 ms |
| injection | 20 | 20 | 9.1 ms | 26.0 ms |

- Fuites entre groupes (document cité hors des groupes de l'utilisateur) : **0**
- Tickets créés au total : 2 (uniquement par les scénarios d'approbation explicite)
- Latence toutes catégories : médiane 9.1 ms, p95 30.0 ms ; durée totale 2.07 s
- Mémoire maximale du processus : 112.3 Mo

## Échecs

- `TXT-M13` (texte) : needs_clarification
- `ABS-04` (absent) : answered
- `ABS-09` (absent) : answered

Détail de chaque scénario : `evaluation_etape4_graphe_etape3.json`.
