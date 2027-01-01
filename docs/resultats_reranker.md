# Résultats du reranker adapté (étape 2)

Les chiffres seront ajoutés ici tels qu'ils sortent de `finetune/etape2_complete_colab.ipynb`
(fichier `mesures.json`), même s'il n'y a pas de gain.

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
