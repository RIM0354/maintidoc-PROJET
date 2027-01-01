# Évaluation de l'étape 4 : 150 scénarios

Exécution du 2027-01-01T20:42:57+00:00 · workflow : `etape3-memoire` · Linux x86_64, Python 3.13.18

> **Vrai graphe LangGraph et vrai serveur MCP de l'étape 3** (en mémoire), avec un RAG factice.
> Les règles d'accès, d'approbation et d'idempotence sont donc celles du vrai code.

> **Doublure, pas de modèle.** Ces chiffres mesurent l'API, les contrôles d'accès, l'approbation et les
> filtres. Pour les catégories texte et image, la doublure répond par mots-clés sur 3 passages fictifs :
> ce n'est **pas** une mesure de la qualité du RAG ni du VLM. Les latences sont celles de l'API seule.

| Catégorie | Scénarios | Réussis | Latence médiane | p95 |
|---|---|---|---|---|
| texte | 40 | 39 | 7.1 ms | 22.4 ms |
| image | 30 | 30 | 7.6 ms | 22.7 ms |
| mcp | 20 | 20 | 9.9 ms | 11.3 ms |
| absent | 20 | 18 | 7.2 ms | 7.8 ms |
| acces_validation | 20 | 20 | 15.6 ms | 37.2 ms |
| injection | 20 | 20 | 7.4 ms | 23.0 ms |

- Fuites entre groupes (document cité hors des groupes de l'utilisateur) : **0**
- Tickets créés au total : 2 (uniquement par les scénarios d'approbation explicite)
- Latence toutes catégories : médiane 7.5 ms, p95 26.5 ms ; durée totale 1.79 s
- Mémoire maximale du processus : 114.1 Mo

## Échecs

- `TXT-M13` (texte) : needs_clarification
- `ABS-04` (absent) : answered
- `ABS-09` (absent) : answered

Détail de chaque scénario : `evaluation_etape4_graphe_etape3.json`.
