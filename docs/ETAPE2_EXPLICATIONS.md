# Étape 2 expliquée simplement (pour l'oral)

Cette note suit l'ordre du travail. Pour chaque morceau : ce que c'est, pourquoi, et où est le code.

## 1. Le corpus : 30 documents libres partout

- **Ce que demande le cahier des charges V2 (§2)** : 30 à 50 documents *autorisés*, sur deux familles
  d'équipements. Nos familles : **pompes** et **moteurs électriques**.
- **Notre règle, plus stricte** : seulement des documents **libres de droits**, avec une preuve pour
  chacun (colonne `preuve_droits` de `corpus/manifest.csv`) :
  - manuels de l'US Army : le document dit lui-même « not subject to copyright » (page 2) ;
  - livres publiés avant 1930 (libres aux États-Unis) **dont tous les auteurs sont morts avant 1956**
    (libres au Maroc et en France, 70 ans après la mort) ; chaque date a une source
    (`corpus/deces_auteurs.csv`) ; date inconnue = livre écarté (21 livres écartés pour ça) ;
  - manuel de formation de la marine américaine : œuvre du gouvernement fédéral.
- **Écartés** (liste et raisons dans `corpus/exclus.csv`) : manuels constructeurs « tous droits
  réservés », WEG et éduscol (réutilisation sous conditions), et même un manuel de l'armée (TM 5-694)
  parce qu'il reproduit des tableaux d'une norme IEEE protégée.
- **Pourquoi les PDF ne sont pas sur GitHub** : on ne redistribue rien. Le dépôt garde la liste,
  l'adresse officielle et l'empreinte SHA-256 de chaque fichier (`corpus/manifest.lock.csv`) ;
  `scripts/download_corpus.py` retélécharge et vérifie.
- **Limites à dire au jury** : documents en anglais (sauf 2 en français) alors que les questions sont
  en français, d'où des modèles multilingues ; livres anciens = technologie ancienne.

## 2. Les métadonnées de chaque élément (V2 §4)

Chaque passage, tableau ou image garde : `document_id`, `version` (début de l'empreinte du fichier),
`page`, `element_id` (ex. `USARMY-TM-5-692-1:p45:table1`), `equipment_type`, `access_groups`.
Une citation dans la réponse pointe vers un `element_id` : on peut vérifier qu'il a vraiment été récupéré.
Code : `maintidoc/extract.py`, `scripts/build_passages.py`.

## 3. La fusion RRF

Plusieurs recherches (mots-clés BM25, vecteurs BGE-M3, CLIP pour les images) donnent chacune une liste.
Leurs scores ne se comparent pas, alors on ne garde que le **rang** : score = somme de 1/(60 + rang).
Un passage bien classé par deux méthodes remonte. Code : `maintidoc/fusion.py` (testé dans
`tests/test_fusion_rerank_schema.py`).

## 4. Le reranker

La recherche par vecteurs encode la question et le passage **séparément**. Le reranker (cross-encoder)
lit **les deux ensemble** : plus précis, mais trop lent pour tout le corpus, donc on l'applique aux
20 meilleurs candidats de la fusion. Modèle : `BAAI/bge-reranker-v2-m3` (multilingue).
Code : `maintidoc/rerank.py`.

## 5. Le jeu d'adaptation (demandé : 800 à 1 500 exemples vérifiés ; obtenu : beaucoup moins, voir plus bas)

1. Qwen (en local) lit un passage et écrit une question en français à laquelle il répond
   (`scripts/generate_questions.py`, méthode inspirée d'InPars).
2. Filtre automatique : BM25 doit retrouver ce passage dans ses 20 premiers résultats.
3. **Négatifs difficiles** : des passages qui partagent le vocabulaire mais ne répondent pas.
4. **Relecture par rim** (`streamlit run scripts/review_triplets.py`) : valider, corriger ou rejeter.
   Seuls ces exemples relus sont appelés « vérifiés ». Les décisions sont dans `finetune/relectures.jsonl`.
5. **Découpage par document** : un même document n'est jamais à la fois en entraînement et en test
   (`finetune/dataset.py`), sinon on mesurerait de la mémorisation. Test = TM 5-813-9 (pompes) et
   TM 5-698-1 (fiabilité).

**Ce qui s'est vraiment passé (à dire honnêtement au jury)**
- La génération tourne sur CPU (environ 1 question par minute) : une soixantaine de candidats le
  1er janvier, loin des 800 demandés.
- Premier passage de rim : 42 « valide » en 72 secondes, trop vite pour lire. Il n'est pas retenu
  comme vérifié (`finetune/relecture_passe1_rapide.md`).
- À la demande de rim, faute de temps, les 51 premiers candidats ont été relus et corrigés par une IA
  (`finetune/relectures_ia.jsonl`, statut « ia »), **y compris le jeu de test**. Ce n'est pas une
  relecture humaine : c'est une limite par rapport à la consigne. rim relira ensuite les questions
  de test (`finetune/relectures.jsonl`) et les mesures seront recalculées sans réentraîner.
- Les jeux sont figés avant l'entraînement : identifiants et SHA-256 dans `finetune/jeux_figes.json`.

## 6. L'entraînement (Google Colab)

Le PC n'a pas de GPU NVIDIA : l'entraînement se fait sur Colab (GPU T4 gratuit), avec
`finetune/train_reranker_colab.ipynb`. Perte : entropie croisée binaire (bon passage = 1,
négatif = 0), 2 epochs, taux d'apprentissage 2e-5. Le modèle obtenu tourne ensuite sur le PC.
Résultat réel du 1er janvier (17 questions d'entraînement, 7 de test) : aucun écart mesurable, car le
reranker d'origine avait déjà tout juste sur ce petit test. Détails : `docs/resultats_reranker.md`.

## 7. La mesure (V2 §5 et §10)

`scripts/eval_reranker.py` compare sur les questions de test : BM25 seul, BGE-M3 seul, fusion RRF
(= sans reranker), RRF + reranker d'origine, RRF + reranker adapté.
- **Recall@5** : la bonne réponse est-elle dans les 5 premiers ?
- **MRR@10** : 1 / rang de la bonne réponse (1 si elle est première).
- **nDCG@5** : récompense une bonne réponse placée haut.
Un test de randomisation dit si l'écart est dû au hasard. Les chiffres sont publiés tels quels,
**même s'il n'y a pas de gain** (exigé par la V2).

## 8. La sortie structurée (V2 §7-8)

`maintidoc/schema.py` : `status` (answered / needs_clarification / abstained), `answer`, `citations`,
`uncertainties`, `clarification_question`, `proposed_action`. Pydantic refuse une réponse sans source,
une clarification sans question, et tout champ inventé comme un « pourcentage de confiance ».
