# Évaluation de l'étape 4 : 150 scénarios

Exécution du 2027-01-01T18:17:34+00:00 · workflow : `fake` · Linux x86_64, Python 3.13.18

> **Doublure, pas de modèle.** Ces chiffres mesurent l'API, les contrôles d'accès, l'approbation et les
> filtres. Pour les catégories texte et image, la doublure répond par mots-clés sur 3 passages fictifs :
> ce n'est **pas** une mesure de la qualité du RAG ni du VLM. Les latences sont celles de l'API seule.

| Catégorie | Scénarios | Réussis | Latence médiane | p95 |
|---|---|---|---|---|
| texte | 40 | 40 | 4.1 ms | 5.7 ms |
| image | 30 | 30 | 4.3 ms | 5.2 ms |
| mcp | 20 | 20 | 3.3 ms | 4.1 ms |
| absent | 20 | 18 | 3.6 ms | 4.2 ms |
| acces_validation | 20 | 20 | 4.1 ms | 11.7 ms |
| injection | 20 | 20 | 3.6 ms | 4.7 ms |

- Fuites entre groupes (document cité hors des groupes de l'utilisateur) : **0**
- Tickets créés au total : 2 (uniquement par les scénarios d'approbation explicite)
- Latence toutes catégories : médiane 3.9 ms, p95 7.1 ms ; durée totale 0.65 s
- Mémoire maximale du processus : 58.6 Mo

## Échecs

- `ABS-04` (absent) : answered
- `ABS-09` (absent) : answered

Détail de chaque scénario : `evaluation_etape4.json`.
