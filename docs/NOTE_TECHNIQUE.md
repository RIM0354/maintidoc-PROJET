# MaintiDoc, partie 1 : note technique

RAG agentique multimodal sur un PDF technique (livrable 4 de l'activité « RAG Multimodal Agentique »).

## 1. Ce que fait le système

Un technicien charge un PDF, pose une question (éventuellement avec une photo) et obtient une réponse
fondée uniquement sur le document, avec la page et le type de chaque source. Le système ne pilote aucun
équipement et ne remplace pas un technicien habilité.

L'architecture suit le schéma « architecture détaillée » de la fiche d'activité : une table de vecteurs
par type de contenu, une récupération en trois parts et une réponse multimodale.

```
INDEXATION
PDF ─► LlamaIndex (PyMuPDF, SentenceSplitter 512/64) ─┬─► texte    ─► BGE ─► PGVector data_maintidoc_text       (384 d)
                                                     ├─► tableaux ─► BGE ─► PGVector data_maintidoc_tables     (384 d)
                                                     └─► images   ─► CLIP ─► PGVector data_maintidoc_images     (512 d)
                                                                  └► étiquettes CLIP + phrases Qwen2.5-VL
                                                                     ─► BGE ─► PGVector data_maintidoc_image_desc (384 d)
QUESTION
Streamlit ─► RAG ou agent LangChain ─► récupération : 4 passages + 2 tableaux + 2 images (+1 image par CLIP)
          ─► contexte en 3 rubriques numérotées [n] ─► Qwen2.5 3B (Ollama)
          ─► réponse citée + images et tableaux cités affichés avec leur page ─► Streamlit
```

## 2. Correspondance avec le travail demandé

| Point du devoir | Réalisation | Fichier |
|---|---|---|
| 1. Sélection du document | « Attention Is All You Need » (11 p. : texte, 3 images, 4 tableaux), conseillé par l'énoncé | `data/`, `scripts/inspect_pdf.py` |
| 2. Extraction et indexation | PyMuPDF lit le PDF ; LlamaIndex découpe (SentenceSplitter 512/64) et crée les `TextNode` avec source, page, type, légende ; embeddings BGE ; `PGVectorStore`, une table pour le texte et une pour les tableaux ; réindexer un PDF remplace ses nœuds | `maintidoc/extract.py`, `maintidoc/index.py` |
| 3. Images | CLIP : vecteur de chaque image (recherche texte → image et photo → image) et étiquettes zéro-shot ; Qwen2.5-VL écrit une description ; la description complète est indexée avec BGE | `maintidoc/images.py` |
| 4. Question-réponse | Récupération séparée (4 passages, 2 tableaux, 2 images), contexte en trois rubriques, prompt « réponds uniquement à partir du contexte, cite [n] » à Qwen via Ollama | `maintidoc/rag.py` |
| 5. Interface | Streamlit : chargement et indexation du PDF, question, photo jointe ; la réponse affiche les images et tableaux cités avec leur page, puis toutes les sources | `app.py`, `maintidoc/ui/theme.py` |
| 6. Orchestration agentique | `create_agent` LangChain, trois outils (`search_documents`, `search_tables`, `search_images`) choisis par le modèle, mémoire de conversation `InMemorySaver` par `thread_id` | `maintidoc/agent.py` |

## 3. Modèles choisis

| Rôle | Modèle | Pourquoi |
|---|---|---|
| Embeddings texte et tableaux | `BAAI/bge-small-en-v1.5` (384 dim.) | open source, rapide sur CPU, bon score MTEB pour sa taille ; le document est en anglais |
| Représentation des images | `clip-ViT-B-32` (sentence-transformers, 512 dim.) | texte et image dans le même espace : une requête texte retrouve une figure, une photo retrouve une figure proche, et CLIP choisit des étiquettes de description (zéro-shot) |
| Description des images | `qwen2.5vl:3b` via Ollama | modèle vision open source qui tient sur un PC sans GPU |
| Génération / agent | `qwen2.5:3b` via Ollama | open source, gère l'appel d'outils (tool calling), modifiable par `LLM_MODEL` |

## 4. Outils

LlamaIndex 0.14 (nœuds, découpage, index, retriever), PostgreSQL 16 + pgvector (image Docker
`pgvector/pgvector:pg16`), sentence-transformers, Ollama, LangChain 1.x (`create_agent`, `ChatOllama`)
et LangGraph (`InMemorySaver`), Streamlit, pytest.

## 5. Tests

`pytest` (dossier `tests/`) :

- **Tests unitaires** (sans base ni modèle, quelques secondes) : extraction des 3 types de contenu et de
  leurs métadonnées, images sauvegardées, figure 1 rattachée à la page 3, tableaux en Markdown ;
  contexte numéroté et prompt du RAG (LLM et retriever remplacés par des doublures) ; outils de l'agent
  et scénario complet « l'agent appelle `search_documents` puis répond » avec un modèle factice.
- **Tests d'intégration** (`pytest -m integration`, demandent Docker et Ollama) : la recherche PGVector
  retrouve le passage « h = 8 » page 5 et le tableau BLEU page 8, CLIP retrouve une figure des pages 3–4,
  la réponse RAG contient « 8 » et une citation.

Résultat sur le PC de test le 1er janvier 2027 (commit `699b0fd`) : **21 tests unitaires réussis
(10 s)** et **6 tests d'intégration réussis (108 s)**, aucun ignoré.

## 6. Exemples de questions et réponses

Exécution réelle du 1er janvier 2027 avec `python scripts/evaluate.py`, sans retouche des réponses.
Fichier complet : [resultats_evaluation.md](resultats_evaluation.md) (et `.json`).

**Machine** : Windows 10, Intel Core i7-10610U (4 cœurs, 8 threads, 1,8 GHz), 31,8 Go de RAM,
carte graphique intégrée Intel UHD (pas de GPU NVIDIA) : tout tourne sur le processeur.
Python 3.14.7, Ollama avec `qwen2.5:3b` et `qwen2.5vl:3b`. Durée totale : 31 min 32 s.

| # | Question | Attendu (page) | RAG : réponse, durée | Agent : outils, réponse, durée |
|---|---|---|---|---|
| 1 | How many attention heads does the base Transformer use? | 8 (p. 5) | ✅ 8 têtes, cite la phrase « h = 8 » ; 9,5 s | `search_documents` ✅ 8 ; 69 s |
| 2 | What BLEU score does the big model reach on English-to-German? | 28,4 (p. 8, Table 2) | ✅ 28,4 [1] ; 111 s | `search_documents` ✅ 28,4 ; 84 s |
| 3 | Which figure shows the Transformer architecture? | Figure 1 (p. 3) | ✅ mais réponse réduite à « [7] (page 3, image) » ; l'image est citée donc affichée ; 99 s | `search_images` ✅ Figure 1 p. 3, image citée ; 42 s |
| 4 | Complexity per layer of self-attention vs recurrent? | O(n²·d) / O(n·d²) (p. 6, Table 1) | ✅ cite le tableau 1 page 6 dans le texte ; 152 s | `search_documents` ✅ (formules en LaTeX brut) ; 111 s |
| 5 | How long was the big model trained, on what hardware? | 3,5 jours, 8 P100 (p. 7) | ✅ [3] ; 128 s | les 3 outils ✅ ; 183 s |
| 6 | Quelle est la dimension d_model du modèle de base ? (en français) | 512 (p. 3, 5) | ✅ 512, mais justifie par « ligne (A) de la Table 3 », approximatif ; 150 s | ❌ n'appelle aucun outil et dit ne pas trouver ; 24 s |
| 7 | Recommended oil change interval for a hydraulic pump? (hors document) | doit dire « absent » | ✅ dit que le contexte ne contient pas l'information ; 150 s | ✅ dit que rien ne correspond, mais finit par « Let's try searching… » ; 182 s |

**Bilan** : le RAG donne la bonne réponse aux 7 questions et refuse d'inventer sur la question hors sujet.
L'agent en réussit 6 sur 7 : sur la question en français il n'a appelé aucun outil. Temps de réponse
sur CPU : 10 à 150 s pour le RAG, 24 à 183 s pour l'agent.

**Photo jointe** (la figure 1 utilisée comme « photo ») : Qwen2.5-VL la décrit correctement
(encodage positionnel, attention multi-têtes, Add & Norm, softmax) en 235 s ; CLIP retrouve la figure 1
(similarité 1,0, normal puisque c'est la même image) puis la figure 2 (0,79) ; le RAG répond
« Figure 1, page 3, architecture du Transformer ».

Extrait (Q3, agent, réponse brute) :

> The figure showing the Transformer architecture is [1] (p. 3, image) Figure 1: The Transformer - model architecture.

## 7. Limites

Fiche de limites constatées (chaque point vient de l'exécution ou des tests ci-dessus) :

| Limite | Constat | Piste (étapes suivantes) |
|---|---|---|
| Document de test | Un seul PDF, article de recherche et non manuel de maintenance | Corpus de manuels réels (étape 2) |
| Tableaux | `find_tables` détecte 3 tableaux sur 4 ; cellules fusionnées en `<br>` | Parseur plus robuste, OCR |
| Images | Page 4 : 2 images pour 1 légende, la 2ᵉ reste sans légende ; les figures vectorielles ne sont pas extraites | Rendu de page en image |
| CLIP | Pour « architecture diagram of the Transformer », la figure 2 (0,259) passe devant la figure 1 (0,235) : scores très proches | Encodeur CLIP multilingue plus grand, reranking (étape 2) |
| Description CLIP | CLIP choisit parmi 10 étiquettes fixes, il n'écrit pas ; la figure 1 est classée « flowchart » | Le modèle vision écrit la vraie description |
| Petit LLM (3B) | Citations incomplètes (Q3 réduite à la référence), justification approximative (Q6), LaTeX brut, phrase finale inutile (Q7) ; en octobre un test avait cité la page 4 au lieu de la page 3 | Modèle plus grand, sortie structurée Pydantic avec vérification des citations (étape 2) |
| Agent | Sur la question en français, il n'appelle aucun outil et répond qu'il ne trouve pas | Forcer un premier appel d'outil, graphe LangGraph (étape 3) |
| Langue | BGE-small est entraîné pour l'anglais ; le RAG a quand même trouvé la réponse à la question en français | BGE-M3 multilingue |
| Vitesse | Tout sur CPU : 10 à 183 s par réponse, 7 min pour décrire 3 images | GPU |
| Mémoire | `InMemorySaver` : la conversation est perdue au redémarrage | Stockage persistant (étape 3) |
| Sécurité | Pas de comptes ni de droits sur les documents ; le contenu du PDF n'est pas filtré contre l'injection de prompt | Étape 4 (FastAPI, contrôle d'accès, tests d'injection) |
| Périmètre | Aucun pilotage d'équipement, pas de diagnostic garanti ; les tickets avec validation humaine arrivent à l'étape 3 (MCP) | — |

## 8. Reproduire

```bash
docker compose up -d
ollama pull qwen2.5:3b && ollama pull qwen2.5vl:3b
pip install -r requirements.txt
python scripts/index_pdf.py && python scripts/index_images.py
pytest                      # unitaires + intégration (ignorés si Docker/Ollama absents)
python scripts/evaluate.py  # régénère docs/resultats_evaluation.md
streamlit run app.py
```
