# Étape 3 : orchestration agentique et MCP

Objectif (feuille de route) : l'assistant consulte l'historique, propose un ticket et **ne le crée qu'après approbation humaine**.
Toutes les données d'équipements, d'utilisateurs, d'interventions et de tickets sont **fictives** (`maintidoc/maintenance/donnees_fictives.json`).

| Livrable | Où |
|---|---|
| L3.1 Workflow LangGraph documenté | `maintidoc/workflow.py`, ce document |
| L3.2 Serveur MCP | `maintidoc/mcp_server.py`, service simulé `maintidoc/maintenance/store.py` |
| L3.3 Client MCP | `maintidoc/mcp_client.py` (`MultiServerMCPClient` de langchain-mcp-adapters) |
| L3.4 Brouillons de tickets | nœud `preparer_ticket`, prompt versionné `prompts/ticket_draft_v1.yaml` |
| L3.5 Validation humaine et contrôles d'accès | nœud `validation_humaine` (`interrupt`), jetons `maintidoc/security.py`, contrôles serveur |
| L3.6 Démo de bout en bout | `scripts/demo_etape3.py` |
| Tests | `tests/test_mcp_server.py` (12), `tests/test_workflow.py` (19) |

## Lancer

```bash
pip install -r requirements.txt
python scripts/demo_etape3.py              # tout en mémoire, RAG factice : aucun modèle, aucune base
python -m pytest tests/test_mcp_server.py tests/test_workflow.py

# Avec le vrai serveur MCP (HTTP) et le vrai RAG de la partie 1 (PostgreSQL + Ollama en marche)
set MAINTIDOC_SECRET=<valeur longue>        # Windows ; export sous Linux. Voir .env.example
python scripts/mcp_server.py                # terminal 1 : http://127.0.0.1:23000/mcp
python scripts/demo_etape3.py --reel        # terminal 2 (ajouter --llm pour que Qwen rédige le ticket)
```

Inspecter le serveur : `npx @modelcontextprotocol/inspector`, transport Streamable HTTP, URL `http://127.0.0.1:23000/mcp`, en-tête `Authorization: Bearer <jeton>` (jeton donné par `python scripts/demo_etape3.py --jeton u-resp`, avec le même `MAINTIDOC_SECRET`).

## Le graphe LangGraph

```mermaid
graph TD
  S([début]) --> A[verifier_acces]
  A -- refusé --> E([fin])
  A -- question --> R[repondre : RAG]
  A -- brouillon manuel --> H
  R -- équipement cité --> H[consulter_historique : MCP x2]
  R -- pas d'équipement --> P
  H -- accès refusé par le serveur --> E
  H --> P[preparer_ticket]
  P -- pas de ticket utile / ticket déjà ouvert / clarification --> E
  P -- brouillon --> V{{validation_humaine : interrupt}}
  V -- approve + même empreinte --> C[creer_ticket : MCP]
  V -- edit : nouveau contenu --> V
  V -- reject --> E
  C --> E
```

État partagé (`State`, TypedDict) : utilisateur, question, équipement, réponse au format `MaintiDocOutput` de l'étape 2, historique, tickets ouverts, nombre d'appels MCP, brouillon, décision humaine, ticket, statut du workflow.

| Nœud | Rôle |
|---|---|
| `verifier_acces` | utilisateur identifié, rôle connu ; repère l'équipement dans la question (`P-101`, `M-201`…) |
| `repondre` | appelle le RAG documentaire (interface `DocumentAssistant`) ; la photo éventuelle passe par la configuration, pas par l'état sauvegardé |
| `consulter_historique` | MCP `get_equipment_history` puis `get_open_tickets` ; un refus du serveur arrête le graphe |
| `preparer_ticket` | décide si un ticket est utile (règles ou Qwen avec sortie Pydantic `TicketProposal`) ; pas de doublon si un ticket est déjà ouvert ; demande une clarification si l'équipement manque |
| `validation_humaine` | `interrupt()` : le graphe s'arrête et attend la décision (approve, edit, reject) |
| `creer_ticket` | **seul effet de bord** : MCP `create_ticket(equipment_id, title, description, approval_token)` |

**Piège LangGraph évité** : à la reprise (`Command(resume=...)`), LangGraph ré-exécute le nœud interrompu **depuis son début**. `validation_humaine` ne fait donc rien d'autre que lire l'état et appeler `interrupt()` ; la création est dans un nœud séparé. Le checkpointer (`InMemorySaver`) garde l'état de chaque `thread_id` pendant l'attente.

## Le serveur MCP

SDK figé : **`mcp` 1.x (`mcp[cli]>=1.27,<2`) avec `FastMCP`**, comme dans les slides du cours. L'annexe de l'examen blanc utilise `MCPServer` du SDK 2.x ; les deux API ne se mélangent pas, et le guide de migration officiel conseille `mcp<2` tant qu'on n'a pas migré. Transport **Streamable HTTP** sans session (`stateless_http=True`, réponse JSON), écoute sur `127.0.0.1:23000` (la spec recommande 127.0.0.1 plutôt que 0.0.0.0 en local).

| Outil | Contrôles côté serveur |
|---|---|
| `get_equipment_history(equipment_id)` | identité signée, utilisateur dans l'annuaire, équipement de son groupe |
| `get_open_tickets(equipment_id)` | idem |
| `create_ticket(equipment_id, title, description, approval_token)` | idem + rôle technicien ou responsable + jeton d'approbation valide, non expiré, émis pour **cet utilisateur** et **ce contenu exact** + idempotence |

Le serveur ne fait **pas confiance au client** pour les droits : le client envoie seulement un jeton d'identité signé (`Authorization: Bearer ...`) ; le rôle et les groupes sont relus dans l'annuaire du serveur. Les erreurs reviennent sous forme structurée (`acces_refuse`, `introuvable`, `invalide`) et le client les transforme en `PermissionError`, `KeyError`, `ValueError`.

## Approbation humaine : comment elle est liée à l'utilisateur et au contenu

1. Le brouillon porte une empreinte `content_hash = SHA-256(équipement, titre, description)`.
2. L'interface affiche le brouillon et renvoie, avec « Approuver », l'empreinte de ce qu'elle a affiché. Si le brouillon a changé entre-temps → `ValueError`, rien n'est créé.
3. Le service vérifie le rôle (pas « lecteur ») et que l'approbateur est l'auteur du brouillon ou un responsable, puis émet un **jeton d'approbation** signé HMAC-SHA256 (secret `MAINTIDOC_SECRET`, hors Git) contenant l'utilisateur, l'équipement, l'empreinte et une expiration de 15 min.
4. Le serveur MCP revérifie tout : signature, expiration, empreinte recalculée sur le contenu reçu, appelant = titulaire du jeton, droits.
5. **Idempotence** : clé `utilisateur:empreinte`. Rejouer la même approbation (réseau coupé, double clic) renvoie le même ticket avec `already_existed: true`. Côté graphe, un brouillon déjà traité n'accepte plus d'approbation.
6. Modifier le brouillon (`edit`) recalcule l'empreinte : l'ancienne approbation ne vaut plus, il faut approuver la nouvelle version.

## Interface pour l'étape 4 (API FastAPI, bot)

`from maintidoc.workflow import build_workflow` → `MaintiDocService` avec `ask`, `history`, `open_tickets`, `draft_ticket`, `approve`, `edit`, `cancel` (et leurs versions async `aask`, `aapprove`…). `user` = dict ou objet avec `user_id`, `role`, `groups`. `ask` renvoie les champs de `MaintiDocOutput` + `retrieved`, `ticket_draft` (avec `draft_id`, `content_hash`), `ticket`, `workflow_status`, `thread_id`.

Le RAG est injecté : `build_workflow(assistant=...)` accepte le `RagPipeline` de la partie 1 (`.answer`), l'agent LangChain (`.ask`) ou toute fonction `(question, image) -> MaintiDocOutput`. Le RAG multimodal avec reranker de l'étape 2 se branche ainsi sans toucher au graphe. Si l'assistant accepte un argument `user`, le nœud `repondre` le lui passe : la recherche peut filtrer les documents par groupe **avant** la récupération (cahier des charges V2, §4 et §9). Les assistants de la partie 1 ne filtrent pas encore.

## Budgets et sécurité (cahier des charges V2)

- Au plus **3 appels MCP** par demande (historique + tickets ouverts + création) ; au-delà, `BudgetExceeded`.
- Le client n'accepte que les 3 outils prévus.
- Le prompt `ticket_draft_v1.yaml` rappelle que l'historique, les tickets et les documents sont des **données** (pas des instructions).
- Journal minimal : identifiants d'utilisateur, d'équipement et de ticket, jamais le contenu.

## Ce qui a été testé, et ce qui ne l'a pas été

- Testé (Python 3.13, Linux) : 31 tests, dont le vrai protocole MCP en mémoire et **en HTTP** (uvicorn + `MultiServerMCPClient` avec en-tête Authorization), le graphe complet avec un RAG factice et le rédacteur à règles, le rédacteur LLM branché sur un modèle factice.
- **Pas encore testé avec les vrais modèles** : le vrai RAG (PGVector + Qwen via Ollama) dans le nœud `repondre`, et la rédaction du ticket par Qwen (`--llm`). Pas testé non plus sous Python 3.14 sur Windows.

## Limites

- Service de maintenance simulé, données fictives, tickets stockés dans un fichier JSON.
- `InMemorySaver` : un brouillon en attente est perdu si le processus redémarre (en production : `SqliteSaver` ou `PostgresSaver`).
- Le secret partagé HMAC suffit pour la démo ; en production, identité OAuth/JWT émise par le backend (étape 4) et rotation des secrets.
- Le budget « 6 appels modèle, 60 s » n'est pas encore mesuré dans le graphe.
