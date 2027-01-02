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

## 5. Le jeu d'adaptation (demandé : 800 à 1 500 triplets vérifiés)

Tout se fait sur un GPU T4 gratuit (Kaggle, ou Colab ; `finetune/etape2_complete_colab.ipynb`, code dans
`finetune/pipeline_colab.py`, testé par `tests/test_pipeline_colab.py`) :
1. **Choix des passages** : texte courant de 300 à 2 000 caractères (pas de sommaire ni d'index),
   pris à tour de rôle dans chacun des 30 documents.
2. **Génération** : Qwen2.5-3B-Instruct (poids ouverts) lit un passage et écrit une question en
   français à laquelle il répond (méthode InPars). Le passage est donc la bonne réponse.
3. **Filtre automatique** : la recherche (BM25 ou BGE-M3) doit retrouver ce passage dans ses 20 premiers
   résultats, sinon la question est trop vague.
4. **Négatifs difficiles** : les passages les mieux classés par la recherche (fusion RRF de BM25 et
   BGE-M3) qui ne sont pas le bon. Ils partagent le vocabulaire mais ne répondent pas.
5. **Contrôle de chaque triplet** par un modèle juge plus gros, Qwen2.5-7B-Instruct : le bon passage
   doit répondre à la question, et un négatif qui y répondrait aussi est retiré. C'est un contrôle
   automatique, **non relu à la main** ; chaque ligne le dit (`verifie_par`). Les vrais comptes
   (générés, filtrés, rejetés, gardés) sont dans `docs/resultats_reranker.md`.
6. **Découpage par document** : un même document n'est jamais à la fois en entraînement et en test
   (`finetune/dataset.py`), sinon on mesurerait de la mémorisation. Test = 6 documents sur 30, choisis
   avant la génération dans les deux familles (pompes et hydraulique, moteurs et électricité).
7. Les jeux sont **figés avant l'entraînement** : empreintes SHA-256 dans `finetune/jeux_figes.json`.

## 6. L'entraînement (GPU T4 gratuit)

Le PC n'a pas de GPU NVIDIA : l'entraînement se fait en ligne (la mesure finale vient de Kaggle, GPU T4). Perte : entropie
croisée binaire (bon passage = 1, négatif = 0), 2 epochs, taux d'apprentissage 2e-5, lots de 4
accumulés 4 fois (lot effectif 16 ; des lots de 16 d'un coup saturaient la mémoire du T4).
Validation pendant l'entraînement : les questions de 2 documents d'entraînement, jamais le test.
Le modèle obtenu tourne ensuite sur le PC.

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
