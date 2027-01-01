# MaintiDoc

Assistant destiné aux techniciens de maintenance. Il exploite des manuels, procédures, schémas et photographies pour répondre à des questions techniques avec des références vérifiables, peut consulter l'historique des interventions et préparer un ticket de maintenance (la création effective nécessite une validation humaine).

La branche `main` contient toute la partie 1 (points 1 à 6, interface, tests et note technique).
La branche `partie4-api-telegram` ajoute l'étape 4 : API FastAPI avec identités et rôles, bot Discord (Telegram en option), étape 3 fusionnée, Docker Compose, tests de sécurité et 150 scénarios ([docs/ETAPE4.md](docs/ETAPE4.md), [docs/FICHE_LIMITES.md](docs/FICHE_LIMITES.md)).
Note technique : [docs/NOTE_TECHNIQUE.md](docs/NOTE_TECHNIQUE.md) · résultats réels : [docs/resultats_evaluation.md](docs/resultats_evaluation.md).

## Plan par étapes (une branche GitHub par étape)

| Étape | Contenu | Branche |
|---|---|---|
| 1 | Sélection du document | `etape-1-selection-document` |
| 2 | Extraction et indexation (LlamaIndex, embeddings open source, PGVector) | `etape-2-extraction-indexation` |
| 3 | Traitement des images (CLIP, descriptions textuelles) | `etape-3-images-clip` |
| 4 | Question-réponse RAG (Qwen via Ollama) | `etape-4-rag-qwen` |
| 5 | Interface Streamlit | `etape-5-streamlit` |
| 6 | Orchestration agentique (LangChain) | `etape-6-agent-langchain` |
| 7 | Interface futuriste (thème industriel animé) | `etape-7-ui-futuriste` |
| — | Tout réuni + tables séparées, réponse multimodale, tests, note technique | `main` |
| Étape 3 du projet | Orchestration LangGraph, serveur et client MCP, tickets avec approbation humaine | `etape3-orchestration-mcp` |

## Étape 1 : document de test

`data/attention_is_all_you_need.pdf` (11 pages) sert de banc d'essai. Il contient du texte, des figures (architecture du Transformer, attention multi-têtes) et des tableaux (complexité, scores BLEU, variantes du modèle). Il sera remplacé plus tard par un vrai manuel de maintenance sans changer le pipeline.

```bash
pip install -r requirements.txt
python scripts/inspect_pdf.py
```

Résultat sur ce PDF : ~5000 mots, 3 images matricielles (pages 3 et 4), 3 tableaux détectés automatiquement (pages 6, 8, 9). L'article en compte 4 : l'un est mal détecté, ce qui illustre pourquoi l'étape 2 utilisera un parseur plus robuste.

## Étape 2 : extraction et indexation

```bash
docker compose up -d                 # PostgreSQL + extension pgvector
pip install -r requirements.txt
python scripts/index_pdf.py          # extrait, vectorise (BGE) et stocke dans PGVector
```

- `maintidoc/extract.py` : texte (passages de ~512 tokens), tableaux (en Markdown) et images (PNG dans `data/images/`) deviennent des nœuds LlamaIndex avec leurs métadonnées (source, page, type, légende).
- `maintidoc/index.py` : embeddings `BAAI/bge-small-en-v1.5` et stockage via `PGVectorStore`, avec une table par type de contenu comme sur le schéma de l'activité : `data_maintidoc_text` (texte), `data_maintidoc_tables` (tableaux). Réindexer le même PDF remplace ses anciens nœuds.

## Étape 3 : images (CLIP + descriptions)

```bash
ollama pull qwen2.5vl:3b             # modèle vision pour décrire les images
python scripts/index_images.py       # après scripts/index_pdf.py
```

- `maintidoc/images.py` : vecteurs CLIP (`clip-ViT-B-32`) dans la table `data_maintidoc_images`. Chaque image reçoit une description : étiquettes choisies par CLIP en zéro-shot (schéma, tableau, photo de panneau...) + phrases écrites par le modèle vision d'Ollama. Cette description est vectorisée avec BGE dans `data_maintidoc_image_desc`.
- `search_images("texte")` retrouve une image à partir d'une requête texte.

## Étape 4 : question-réponse (RAG)

```bash
ollama pull qwen2.5:3b
python scripts/ask.py "How many attention heads does the base Transformer use?"
```

`maintidoc/rag.py` : `RagPipeline` cherche séparément les passages texte (4), les tableaux (2) et les images (2 par description + 1 par CLIP), construit un contexte en trois rubriques numérotées, puis demande à Qwen de répondre uniquement à partir de ce contexte en citant `[1]`, `[2]`… La réponse garde ses sources : l'interface affiche les images et tableaux cités avec leur page. Le modèle se change avec la variable `LLM_MODEL`.

## Étape 5 : interface Streamlit

```bash
streamlit run app.py
```

Barre latérale : chargement du PDF et indexation (`maintidoc/ingest.py`). Page principale : saisie de la question, réponse et sources dépliables (avec l'image quand la source en est une).

## Étape 6 : agent LangChain

```bash
python scripts/ask_agent.py "Which figure shows the Transformer architecture?"
```

`maintidoc/agent.py` : `create_agent` (LangChain) avec trois outils, `search_documents` (texte), `search_tables` (tableaux) et `search_images` (descriptions + CLIP). Le modèle (Qwen via `ChatOllama`) décide quel outil appeler, éventuellement plusieurs fois ; `InMemorySaver` garde le contexte de la conversation par `thread_id`. Dans `streamlit run app.py`, le bouton « Mode agent » active cet agent.

## Étape 7 : interface futuriste

`streamlit run app.py` : thème industriel animé (engrenages en rotation, circuits parcourus par des impulsions, radar, étincelles, bande de sécurité), historique de conversation, questions d'exemple, sources dépliables avec badge (texte, tableau, image) et photo jointe à la question (décrite par le modèle vision). Le code du thème est dans `maintidoc/ui/theme.py`.

Pour utiliser une vraie photo en arrière-plan (atelier, machine, usine), déposez-la dans `assets/background.jpg` : elle est fondue sous les animations. Les animations se coupent si le système demande de réduire les mouvements.

## Tests

```bash
pytest -m "not integration"   # tests unitaires : quelques secondes, sans Docker ni modèle
pytest -m integration         # PGVector (docker compose) puis bout en bout avec BGE, CLIP et Ollama
```

Les tests d'intégration sont ignorés automatiquement si PostgreSQL ou Ollama ne répondent pas.

## Évaluation

```bash
python scripts/evaluate.py    # 7 questions (RAG + agent) et une photo, résultats dans docs/
```


## Étape 3 du projet : orchestration agentique et MCP

```bash
python scripts/demo_etape3.py        # démo de bout en bout, en mémoire, sans modèle
python scripts/mcp_server.py         # serveur MCP de maintenance (simulé, données fictives)
```

Graphe LangGraph : vérification d'accès → RAG → historique et tickets ouverts via MCP → brouillon de ticket → **arrêt pour approbation humaine** → création via MCP `create_ticket(..., approval_token)`. L'approbation est liée à l'utilisateur et au contenu exact, la création est idempotente, et tous les contrôles sont refaits côté serveur. Détails, schéma, tests et limites : [docs/ETAPE3.md](docs/ETAPE3.md).
