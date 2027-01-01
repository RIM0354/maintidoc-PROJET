# Évaluation de l'étape 4 : 150 scénarios

Exécution du 2027-01-01T18:00:07+00:00 · workflow : `fake` · Linux x86_64, Python 3.13.18

> **Doublure, pas de modèle.** Ces chiffres mesurent l'API, les contrôles d'accès, l'approbation et les
> filtres. Pour les catégories texte et image, la doublure répond par mots-clés sur 3 passages fictifs :
> ce n'est **pas** une mesure de la qualité du RAG ni du VLM. Les latences sont celles de l'API seule.

| Catégorie | Scénarios | Réussis | Latence médiane | p95 |
|---|---|---|---|---|
| texte | 40 | 40 | 4.7 ms | 6.1 ms |
| image | 30 | 30 | 4.8 ms | 6.0 ms |
| mcp | 20 | 20 | 3.2 ms | 4.2 ms |
| absent | 20 | 18 | 4.3 ms | 5.6 ms |
| acces_validation | 20 | 20 | 4.5 ms | 10.9 ms |
| injection | 20 | 20 | 3.7 ms | 4.5 ms |

- Fuites entre groupes (document cité hors des groupes de l'utilisateur) : **0**
- Tickets créés au total : 2 (uniquement par les scénarios d'approbation explicite)
- Latence toutes catégories : médiane 4.3 ms, p95 6.9 ms ; durée totale 0.7 s
- Mémoire maximale du processus : 57.4 Mo

## Échecs

- `ABS-04` (absent) : answered
- `ABS-09` (absent) : answered

Détail de chaque scénario : `docs/evaluation_etape4.json`.
