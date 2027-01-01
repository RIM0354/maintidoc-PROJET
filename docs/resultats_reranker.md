# Résultats du reranker adapté (étape 2), 1er janvier 2027

Chiffres réels, mesurés sur Google Colab (GPU Tesla T4) avec `finetune/train_reranker_colab.ipynb`.
**Aucun gain mesurable : le test est trop facile pour départager les deux modèles.**

## Données utilisées

| | Questions | D'où elles viennent |
|---|---|---|
| Entraînement | 17 | 21 questions du jeu « train »… |
| Validation | 4 | … dont 4 mises de côté (20 %) pour suivre l'entraînement |
| Test | 7 | documents USARMY-TM-5-813-9 et USARMY-TM-5-698-1, jamais vus à l'entraînement |

- Pourquoi 7 questions de test et pas 13 comme annoncé avant : un contrôle a trouvé une fuite.
  Des passages des documents de test servaient de « mauvais exemples » (négatifs) à l'entraînement.
  Après correction (négatifs pris uniquement dans les documents du même jeu), il reste 7 questions
  de test qui ont encore au moins un négatif. Les 21 questions d'entraînement n'ont pas changé.
- Toutes ces questions ont été relues par une IA, pas par un humain (`relu_par: ia` dans
  `finetune/jeux_figes.json`). rim relira les 7 questions de test ; les mesures seront refaites
  sans réentraîner.
- Empreintes SHA-256 vérifiées par le notebook avant l'entraînement :
  train `214802d0…`, test `dfae1b01…`.
- 59 paires (question, passage) pour l'entraînement : 17 bonnes réponses et 42 négatifs.

## Entraînement

- Modèle de départ : `BAAI/bge-reranker-v2-m3` (568 M de paramètres).
- 2 epochs, taux d'apprentissage 2e-5, lot effectif de 16 (4 × 4 avec accumulation), fp16,
  gradient checkpointing. Cela fait 8 pas d'entraînement, en 1 min 19 s.
- Premier essai avec des lots de 16 d'un coup : mémoire du T4 saturée (`OutOfMemoryError`). Corrigé
  avec des lots de 4 accumulés 4 fois : même lot effectif, moins de mémoire.
- La perte n'a pas été affichée : avec 8 pas, on n'atteint jamais l'intervalle d'affichage (20 pas).
- Modèle sauvegardé en demi-précision (fp16) : archive de 1 048 621 645 octets (environ 1 Go).

## Mesures

Pour chaque question, on donne au reranker la bonne réponse et ses négatifs difficiles
(de 1 à 3 selon la question), et on regarde à quel rang il place la bonne réponse.

| | MAP | MRR@10 | nDCG@10 |
|---|---|---|---|
| Validation (4 questions), avant entraînement | 1,0 | 1,0 | 1,0 |
| Validation, après epoch 1 et après epoch 2 | 1,0 | 1,0 | 1,0 |
| Test (7 questions), reranker d'origine | 1,0 | 1,0 | 1,0 |
| Test (7 questions), reranker adapté | 1,0 | 1,0 | 1,0 |

Question par question (test) :

| Document | Candidats | Rang de la bonne réponse, origine | Rang, adapté |
|---|---|---|---|
| USARMY-TM-5-813-9 | 2 | 1 | 1 |
| USARMY-TM-5-698-1 | 3 | 1 | 1 |
| USARMY-TM-5-813-9 | 4 | 1 | 1 |
| USARMY-TM-5-698-1 | 4 | 1 | 1 |
| USARMY-TM-5-698-1 | 4 | 1 | 1 |
| USARMY-TM-5-813-9 | 2 | 1 | 1 |
| USARMY-TM-5-698-1 | 2 | 1 | 1 |

## Ce qu'on peut en conclure (et ce qu'on ne peut pas)

- Le reranker d'origine classe déjà la bonne réponse en tête pour les 7 questions. Il n'y a donc
  aucune marge pour voir un progrès : **ce test ne montre ni gain ni perte**.
- Avec 7 questions et 2 à 4 candidats chacune, un écart, même s'il y en avait eu, n'aurait été
  qu'indicatif, question par question, et pas une preuve d'amélioration générale.
- La V2 demande 800 à 1 500 exemples vérifiés ; ici il y en a 28 (21 + 7), relus par une IA.
  C'est une version réduite, faite le 1er janvier faute de temps.
- Pour un test qui départage vraiment : plus de questions, et des candidats plus durs (les 10
  à 20 premiers passages trouvés par BM25 + BGE-M3 sur tout le corpus, au lieu de 1 à 3 négatifs).
  C'est ce que fait `scripts/eval_reranker.py` une fois les passages reconstruits.

## Évaluation réaliste : protocole fixé AVANT de voir les scores (1er janvier, 21:15)

Le test ci-dessus est trop facile. On refait la mesure comme dans l'application :

1. Mêmes 7 questions de test (`data/triplets/test.jsonl`, SHA-256 `dfae1b01…`).
2. Corpus : le `data/corpus/passages.jsonl` final des 30 documents (après la fin de la reconstruction).
   Si une bonne réponse n'existe plus dans ce fichier, le script s'arrête sans mesurer.
3. Recherche sans reranker : BM25 sur tout le corpus, 50 premiers passages.
   BGE-M3 (recherche dense) n'est pas utilisé ici : l'encodage de tout le corpus sur le processeur
   du PC prendrait plusieurs heures. C'est une limite, notée.
4. Les 20 premiers sont reclassés par le reranker d'origine, puis par le reranker adapté.
5. Métriques : Recall@5, MRR@10, nDCG@5, rang de la bonne réponse question par question,
   et test de randomisation apparié (adapté vs origine) sur nDCG@5.
6. Commande : `python scripts/eval_reranker.py --sans-dense --adapte models/reranker-maintidoc-v1`.
   Sortie : `docs/resultats_reranker_recherche.md` et `.json`, publiés tels quels, même sans gain.

Avec 7 questions, tout écart reste indicatif, question par question.
