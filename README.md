# MaintiDoc

MaintiDoc est un assistant pour les techniciens de maintenance. Il lit des manuels (texte, tableaux, schémas, photos), répond à une question technique **en citant le document et la page**, regarde l'historique des interventions et prépare un ticket de maintenance. Le ticket n'est créé **qu'après le clic d'approbation d'un humain**.

Projet du cours « IA Générative Multi Modale ». Ce fichier suffit pour comprendre le projet ; le dossier `docs/` garde les détails techniques de chaque étape.

---

## 1. Vue d'ensemble

```
 Technicien ── Discord (bot) ─┐
 Technicien ── client web ────┤  identité → rôle → groupes d'équipements
                              ▼
                        API FastAPI  (quotas, filtres anti-injection, budget de temps, journal)
                              ▼
                   Graphe LangGraph (étape 3)
   photo → OCR local + modèle de vision → recherche filtrée par groupe (BM25 + vecteurs, fusion RRF, reranker)
         → réponse Qwen citée → vérification des citations → historique via MCP
         → brouillon de ticket → ARRÊT : approbation humaine → create_ticket via MCP
                              ▼
          PostgreSQL + PGVector (une table par type : texte, tableaux, images CLIP, descriptions d'images)
```

Tout tourne en local avec des modèles open source : **Qwen2.5 3B** et **Qwen2.5-VL 3B** via Ollama, **BGE** pour les vecteurs, **CLIP** pour les images, **bge-reranker-v2-m3** pour reclasser.

## 2. Les étapes du projet

| Étape | Ce qui est fait | Code principal |
|---|---|---|
| **1. RAG multimodal de base** | Extraction PDF (texte, tableaux, images), indexation PGVector, CLIP + descriptions d'images, questions-réponses citées, agent LangChain, interface Streamlit au thème industriel | `maintidoc/extract.py`, `index.py`, `images.py`, `rag.py`, `agent.py`, `app.py` |
| **2. Corpus réel, fusion et reranker** | 30 manuels libres de droits (pompes, moteurs électriques), métadonnées, recherche BM25 + BGE-M3 fusionnée (RRF), reranker adapté sur Google Colab, sortie structurée | `corpus/`, `maintidoc/fusion.py`, `rerank.py`, `schema.py`, `finetune/`, `scripts/eval_reranker.py` |
| **3. Orchestration agentique et MCP** | Graphe LangGraph, serveur et client MCP (historique, tickets), approbation humaine signée, création idempotente | `maintidoc/workflow.py`, `mcp_server.py`, `mcp_client.py`, `security.py` |
| **4. API, bot Discord, déploiement** | API FastAPI avec rôles et groupes, bot Discord, client web JWT, OCR + vision sur les photos, Docker Compose, Prometheus/Grafana, MLflow, tests en CI, 150 scénarios | `maintidoc/api/`, `maintidoc/bot/discord_bot.py`, `client_web.py`, `eval/`, `docker-compose.yml` |

### Étape 1 : RAG multimodal
- Chaque PDF devient des morceaux de texte (~512 tokens), des tableaux (Markdown) et des images, avec source, page et type.
- Une table PGVector par type : `data_maintidoc_text`, `_tables`, `_images` (vecteurs CLIP) et `_image_desc` (description écrite par CLIP + Qwen2.5-VL).
- `RagPipeline` cherche séparément texte, tableaux et images, puis demande à Qwen de répondre **uniquement** avec ce contexte, en citant `[1]`, `[2]`… L'interface montre les images et tableaux cités avec leur page.
- Résultat mesuré sur le PC (7 questions, processeur sans GPU) : RAG 7/7, agent 6/7, 31 min au total ([docs/resultats_evaluation.md](docs/resultats_evaluation.md)).

### Étape 2 : corpus légal, fusion, reranker
- **Corpus : 30 documents**, tous libres aux États-Unis **et** 70 ans après la mort de l'auteur : 6 manuels techniques de l'US Army, 1 manuel de la marine américaine (NEETS), 23 livres anciens. Preuve pour chacun dans `corpus/manifest.csv` et `corpus/deces_auteurs.csv` ; documents écartés et raison dans `corpus/exclus.csv`.
- **Les PDF ne sont pas dans Git** : le dépôt garde l'adresse officielle et l'empreinte SHA-256 (`corpus/manifest.lock.csv`). `scripts/download_corpus.py` les retélécharge et les vérifie.
- **Recherche** : BM25 et BGE-M3 fusionnés par RRF (k = 60), puis les 20 premiers reclassés par le reranker.
- **Adaptation du reranker** : questions générées depuis les passages (Qwen2.5-3B), filtrées, négatifs difficiles, contrôle par Qwen2.5-7B ; découpage par document (un document n'est jamais à la fois en entraînement et en test) ; jeux figés par SHA-256 avant l'entraînement (`finetune/jeux_figes.json`). Entraînement sur GPU T4 (Kaggle) : `finetune/etape2_complete_colab.ipynb`.
- **Sortie structurée** (`maintidoc/schema.py`) : `answered`, `needs_clarification` ou `abstained`, avec citations et incertitudes ; une réponse sans source est refusée.

**Mesures du reranker** (214 questions de test, 946 triplets valides, 6 documents de test jamais vus à l'entraînement) :

| Méthode | Recall@5 | MRR@10 | nDCG@5 |
|---|---|---|---|
| BM25 seul | 0,206 | 0,141 | 0,151 |
| BGE-M3 seul | 0,724 | 0,605 | 0,625 |
| Fusion RRF (sans reranker) | 0,617 | 0,403 | 0,442 |
| RRF + reranker d'origine | 0,804 | 0,717 | 0,736 |
| RRF + reranker adapté | 0,818 | 0,748 | 0,765 |

L'adaptation améliore le nDCG@5 de 0,028 par rapport au reranker d'origine (p = 0,019). Par rapport à la fusion seule, le reranker adapté passe le nDCG@5 de 0,442 à 0,765 (p < 0,001). Questions écrites et contrôlées par des modèles, sans relecture humaine. Détail : [docs/resultats_reranker.md](docs/resultats_reranker.md).

### Étape 3 : LangGraph + MCP
- Graphe : vérifier l'accès → répondre (RAG) → consulter l'historique (MCP) → préparer le brouillon → **s'arrêter pour approbation** → créer le ticket via MCP.
- Serveur MCP (FastMCP, Streamable HTTP sur `127.0.0.1:23000/mcp`), données de maintenance **fictives**.
- Sécurité : un secret local (`MAINTIDOC_SECRET`) signe un jeton d'identité et un jeton d'approbation lié à l'utilisateur et au contenu exact du ticket (15 min). Le serveur refait tous les contrôles. Seuls l'auteur du brouillon ou un responsable peuvent approuver. Un même ticket n'est jamais créé deux fois.

### Étape 4 : API, bot Discord, déploiement
- **API FastAPI** : identité → rôle → groupes d'équipements (`config/users.yaml`, annuaire fictif), quotas, budget de temps (60 s par défaut), filtres d'entrée et de sortie contre l'injection.
- **Bot Discord** (client principal, commandes slash) et **client web** avec connexion JWT.
- **Photos** : OCR local (rapidocr) + Qwen2.5-VL ; si la photo est illisible, MaintiDoc demande une précision.
- **Vérification** : chaque citation doit soutenir sa phrase (`maintidoc/evidence.py`) ; au plus 6 appels de modèle par question.
- **Suivi** : `/metrics` → Prometheus → Grafana ; évaluations enregistrées dans MLflow ; tests automatiques sur GitHub Actions.

Évaluation automatique sur 150 scénarios (sans modèle, pour tester l'API, les accès, l'approbation et les filtres) : 148/150 réussis avec la doublure et 147/150 avec le vrai graphe de l'étape 3 ([docs/evaluation_etape4_graphe_etape3.md](docs/evaluation_etape4_graphe_etape3.md)), 0 fuite entre groupes (questions posées une par une), 100 % de citations valides sur 77 ([docs/evaluation_etape4.md](docs/evaluation_etape4.md)). **Ce n'est pas une mesure de la qualité des réponses.**

Essai réel sur le PC (vrais manuels TM 5-813-9 et TM 5-692-2, vrai graphe, Qwen sur processeur) : 6/6 tests d'intégration, 0 fuite entre groupes (questions posées une par une), 5 à 245 s par question. Essai dans Discord par rim : OK.

**Évaluation réelle** (vrai corpus, vrai graphe, Qwen2.5 3B sur le processeur du PC, 2 janvier 2027) : **35 scénarios passés** (échantillon de 48 tiré des 144 scénarios réels), car l'essai a été arrêté à 12 h 12 pour tenir le délai de livraison. **22 sur 35 réussissent (63 %)**, en mode de contrôle des citations `strict`.

| Catégorie | Réussis |
|---|---|
| texte | 0 / 6 |
| image | 2 / 6 |
| MCP et tickets | 6 / 6 |
| hors manuels (information absente) | 4 / 6 |
| accès | 6 / 6 |
| injection | 4 / 5 |

| Indicateur | Valeur |
|---|---|
| Recherche (8 questions) : Recall@5 · nDCG@5 · MRR@10 | 0,50 · 0,34 · 0,28 |
| Recherche seule sur 40 questions : Recall@5 · nDCG@5 · MRR@10 | 0,70 · 0,61 · 0,60 |
| Abstentions ou demandes de précision | 94 % |
| Citations qui soutiennent leur phrase (contrôle automatique, objectif ≥ 90 %) | 5,3 % (19 citations) |
| Appels au modèle par question (budget 6) | 3,6 en moyenne |
| Fuites entre groupes (questions posées une par une) | 0 |
| Tickets créés | 2, tous après approbation |
| Dépassements du délai de 900 s | 6 |
| Latence médiane / p95 | environ 97 s / 900 s |

**Lecture honnête** : la sécurité (accès, MCP, approbation, fuites) tient, mais les réponses texte échouent. La cause principale observée : le contrôle des citations fait par Qwen 3B retire aussi des citations justes (exemple : une bonne réponse sur la cavitation citant TM 5-813-9 p. 15 a été retirée) ; seules 5,3 % des citations sont jugées conformes. MaintiDoc s'abstient alors au lieu de répondre, d'où 94 % d'abstentions. Rapport complet : [docs/evaluation_etape4_reel.md](docs/evaluation_etape4_reel.md) (mode de contrôle `strict`).

## 3. Installation

Prérequis : Python 3.12 ou plus, Docker, [Ollama](https://ollama.com).

```bash
git clone https://github.com/RIM0354/maintidoc-PROJET.git
cd maintidoc-PROJET
python -m venv .venv            # Windows : .venv\Scripts\Activate.ps1   Linux : source .venv/bin/activate
pip install -r requirements.txt -r requirements-api.txt
python scripts/make_secrets.py  # crée .env avec des secrets aléatoires (jamais dans Git)
ollama pull qwen2.5:3b
ollama pull qwen2.5vl:3b
docker compose up -d db         # PostgreSQL + pgvector
```

Les secrets (jeton du bot Discord, `MAINTIDOC_SECRET`, mots de passe) restent dans `.env`, ignoré par Git. Modèle : `.env.example`.

## 4. Lancement

**Partie 1 (interface Streamlit, un PDF) :**
```bash
# PDF de test de la partie 1 (pas dans Git) : article « Attention Is All You Need », lien officiel arXiv
curl -L -o data/attention_is_all_you_need.pdf https://arxiv.org/pdf/1706.03762
python scripts/index_pdf.py mon_manuel.pdf && python scripts/index_images.py mon_manuel.pdf
streamlit run app.py
```

**Corpus de l'étape 2 :**
```bash
python scripts/download_corpus.py        # télécharge les 30 PDF
python scripts/download_corpus.py --verifier   # vérifie leur SHA-256
python scripts/build_passages.py         # découpe en passages (data/corpus/passages.jsonl)
# tables à part pour le corpus (obligatoire) ; PowerShell : $env:MAINTIDOC_TABLE_PREFIX="corpus"
export MAINTIDOC_TABLE_PREFIX=corpus
python scripts/index_passages.py data/corpus/passages.jsonl USARMY-TM-5-813-9 USARMY-TM-5-692-2
python scripts/index_figures.py USARMY-TM-5-813-9 USARMY-TM-5-692-2 --max 20   # figures (CLIP + Qwen-VL, long sur CPU)
python scripts/eval_reranker.py          # compare BM25, BGE-M3, RRF, reranker d'origine et adapté
```

**Étapes 3 et 4 (API + bot Discord) :**
```bash
python scripts/demo_etape3.py                                   # démo du graphe, sans modèle
uvicorn maintidoc.api.main:app --host 127.0.0.1 --port 8040     # API
python -m maintidoc.bot.discord_bot                             # bot Discord (lit .env)
# ou tout en Docker :
docker compose up -d --build mcp api bot
docker compose --profile observabilite up -d prometheus grafana # http://127.0.0.1:3000
```
Le mode est choisi par `MAINTIDOC_WORKFLOW` dans `.env` : `fake` (doublure), `maintidoc.api.workflow:build_etape3_demo` (vrai graphe, RAG factice) ou `maintidoc.api.workflow:build_etape3_reel` (vrai graphe, vrais manuels, Qwen). En mode réel, mettre aussi dans `.env` le même `MAINTIDOC_TABLE_PREFIX` qu'à l'indexation et `MAINTIDOC_TIMEOUT_S=300` sur un PC sans GPU. La création du bot Discord et l'association des comptes sont décrites dans [docs/ETAPE4.md](docs/ETAPE4.md).

Options de recherche de l'étape 2 dans l'assistant (`.env`, **désactivées par défaut** car plus lentes sur processeur) :

| Variable | Valeur | Effet |
|---|---|---|
| `MAINTIDOC_FUSION` | `1` | ajoute BM25 à la recherche vectorielle, filtré par groupe **avant** la fusion RRF |
| `MAINTIDOC_RERANKER` | `1` ou chemin d'un modèle | reclasse les passages avec le reranker d'origine (`1`) ou le reranker adapté (ex. `models/reranker-maintidoc-v2`) |
| `MAINTIDOC_RERANK_CANDIDATES` | `20` (défaut) | nombre de passages relus par le reranker |
| `MAINTIDOC_EVIDENCE_MODE` | `strict` (défaut) ou `signaler` | `signaler` garde, avec un avertissement, une citation contestée par le seul modèle ; un chiffre faux est toujours retiré |

**Évaluation réelle :**
```bash
python eval/run_scenarios.py --workflow maintidoc.api.workflow:build_etape3_reel \
  --scenarios eval/scenarios_reels.yaml --echantillon 30 --out docs/evaluation_etape4_reel --mlflow
```

## 5. Tests

```bash
pytest -m "not integration"      # tests sans modèle ni base (quelques secondes) ; ceux du PDF de test sont ignorés s'il est absent
pytest -m integration            # avec PostgreSQL et Ollama (ignorés s'ils ne répondent pas)
python eval/run_scenarios.py     # 150 scénarios → docs/evaluation_etape4.md
```

## 6. Limites

- **Matériel** : le PC n'a pas de GPU NVIDIA, donc 5 à 245 s par réponse ; l'objectif p95 < 30 s n'est pas tenu. Modèles 3B au lieu de 7B pour la même raison.
- **Corpus** : manuels anciens et en anglais (règle stricte « libre partout »), donc technologie parfois dépassée.
- **Contrôle des citations trop strict** : avec Qwen 3B, il rejette aussi des citations justes, d'où beaucoup d'abstentions (évaluation réelle : 0/6 en texte). Un modèle juge plus gros (GPU) corrigerait ce point ; le réglage `MAINTIDOC_EVIDENCE_MODE=signaler` garde ces citations avec un avertissement. Les chiffres 22/35 sont ceux du mode `strict` ; le mode `signaler` n'a été essayé en réel que sur 2 questions : une réponse juste (cavitation, TM 5-813-9 p. 15, environ 2 min 30) et une incomplète (TXT-01).
- **Vérification** : citations et triplets contrôlés automatiquement (règles + modèle juge), pas relus un par un par un humain.
- **Données fictives** : équipements, historique, tickets et utilisateurs sont inventés pour la démonstration.
- **Déploiement** : local (127.0.0.1), sans HTTPS ni mise en ligne.
- **Ce que MaintiDoc ne fait pas** : il ne pilote aucune machine, ne garantit aucun diagnostic, ne remplace pas les consignes de sécurité et ne crée aucun ticket sans approbation humaine.

Fiche complète : [docs/FICHE_LIMITES.md](docs/FICHE_LIMITES.md).

## 7. Plan du dépôt

| Dossier | Contenu |
|---|---|
| `maintidoc/` | Code de l'assistant (RAG, images, fusion, reranker, graphe, MCP, sécurité, API, bot) |
| `app.py`, `client_web.py` | Interface Streamlit et client web |
| `scripts/` | Indexation, corpus, évaluation, secrets, serveur MCP |
| `corpus/` | Liste des 30 documents, preuves de droits, empreintes (pas les PDF) |
| `finetune/` | Jeu d'adaptation, notebook Colab, métriques |
| `eval/` | Scénarios et script d'évaluation |
| `config/` | Annuaire fictif (rôles, groupes) |
| `tests/` | Tests automatiques |
| `docs/` | Détails de chaque étape, résultats mesurés |
| `data/` | Données locales (PDF, images, index : ignorés par Git) |
