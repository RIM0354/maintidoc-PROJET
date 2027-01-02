# Résultats du reranker adapté (étape 2)

Mesure du 2 janvier 2027 sur Kaggle (2 GPU T4). Chiffres bruts : `finetune/mesures.json`.

## Résultats sur 214 questions de test (6 documents jamais vus à l'entraînement)

| Méthode | Recall@5 | MRR@10 | nDCG@5 |
|---|---|---|---|
| BM25 seul | 0,206 | 0,141 | 0,151 |
| BGE-M3 seul | 0,724 | 0,605 | 0,625 |
| Fusion RRF (sans reranker) | 0,617 | 0,403 | 0,442 |
| RRF + reranker d'origine | 0,804 | 0,717 | 0,736 |
| RRF + reranker adapté | 0,818 | 0,748 | 0,765 |

- L'adaptation améliore le nDCG@5 de 0,028 par rapport au reranker d'origine (p = 0,019).
- Par rapport à la fusion seule, le reranker adapté passe le nDCG@5 de 0,442 à 0,765 (p < 0,001).
- La fusion RRF fait moins bien que BGE-M3 seul : les questions sont en français et presque tous les
  manuels en anglais, donc BM25 (mots-clés) retrouve peu et tire la fusion vers le bas.

Mesure secondaire, sur les seules questions dont le passage était dans les 20 premiers de BM25 ou de BGE-M3 :

| Méthode | Recall@5 | MRR@10 | nDCG@5 |
|---|---|---|---|
| BM25 seul | 0,238 | 0,163 | 0,174 |
| BGE-M3 seul | 0,838 | 0,700 | 0,723 |
| Fusion RRF (sans reranker) | 0,708 | 0,463 | 0,508 |
| RRF + reranker d'origine | 0,924 | 0,824 | 0,846 |
| RRF + reranker adapté | 0,941 | 0,860 | 0,879 |

## Comptes réels

| Étape | Nombre |
|---|---|
| Passages choisis | 1 700 |
| Questions générées (Qwen2.5-3B) | 1 381 |
| Triplets après filtre de recherche et négatifs difficiles | 1 147 (892 train, 255 test) |
| Triplets contrôlés par le juge (Qwen2.5-7B) | 1 118 |
| **Triplets valides** | **946** (732 train, 214 test) |
| Triplets rejetés par le juge | 172 (131 train, 41 test) |
| Train effectif / validation | 653 / 79 questions |

Entraînement : 511 s, perte de 0,729 à 0,107 ; validation nDCG@10 de 0,961 à 0,995.

## À savoir pour lire ces chiffres

- Les questions ont été **écrites et contrôlées par des modèles**, pas par des humains : aucune relecture
  à la main. Les scores peuvent être plus optimistes que sur de vraies questions de techniciens.
- Une seule réponse est comptée juste par question (le passage d'où elle vient).
- Les jeux sont figés avant l'entraînement (empreintes dans `finetune/jeux_figes.json`).
- Le modèle adapté n'est pas dans le dépôt (trop lourd). Dans l'application, le reranker est une option,
  désactivée par défaut (`MAINTIDOC_RERANKER`) car il est lent sans GPU.

## Écarts par rapport au protocole prévu (faute de temps de GPU)

- 1 700 passages au lieu d'environ 2 700.
- Juge : 3 négatifs contrôlés par question (au lieu de 5), test contrôlé en premier, arrêt prévu après
  900 triplets valides : 29 triplets d'entraînement n'ont pas été contrôlés et ne sont pas utilisés.
- Passages coupés à 1 024 jetons et lots de 16 pour BGE-M3 (mémoire du T4).
- Le calcul a été relancé après des interruptions ; aucun score de test de ce nouveau jeu n'avait été vu avant.



## Protocole, fixé AVANT de voir les scores (1er janvier 2027)

1. Jeu d'adaptation : environ 2 700 passages des 30 documents, une question générée par passage
   (Qwen2.5-3B-Instruct), filtre de recherche, négatifs difficiles, contrôle automatique par
   Qwen2.5-7B-Instruct (seuil 0,5 fixé d'avance). Comptes réels à chaque étape.
2. Découpage par document : 6 documents de test (`finetune/dataset.py`, `TEST_DOCUMENTS`).
3. Entraînement : `BAAI/bge-reranker-v2-m3`, entropie croisée binaire, 2 epochs, lr 2e-5.
4. Mesure sur toutes les questions de test, avec la vraie recherche sur tout le corpus :
   BM25 seul, BGE-M3 seul, fusion RRF k = 60 (= sans reranker), puis les 20 premiers de la fusion
   reclassés par le reranker d'origine et par le reranker adapté.
5. Métriques : Recall@5, MRR@10, nDCG@5, rang de la bonne réponse question par question, test de
   randomisation apparié sur nDCG@5 (adapté contre origine, adapté contre sans reranker).
