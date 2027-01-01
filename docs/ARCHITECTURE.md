# MaintiDoc : cadrage, architecture, flux et risques

Cahier des charges V2, livrable 1 (« cadrage et architecture : diagrammes, flux, risques »).
Les schémas sont écrits en Mermaid : GitHub les affiche directement.

## 1. Cadrage

| Élément | Choix |
|---|---|
| Utilisateurs | techniciens (groupe pompes ou moteurs), responsable (les deux), lecteur (questions seulement) : **fictifs** |
| Corpus | manuels de maintenance libres de droits (US Army TM, US Navy NEETS, ouvrages anciens) : étape 2 |
| Entrées | question en français, photo d'équipement, PDF indexés |
| Sorties | réponse sourcée (document, page, élément), demande de précision, abstention, brouillon de ticket |
| Ce que MaintiDoc ne fait pas | piloter une machine, garantir un diagnostic, créer un ticket sans approbation humaine |

## 2. Architecture

```mermaid
flowchart LR
  subgraph Clients
    D[Bot Discord<br/>discord.py]
    T[Bot Telegram<br/>option]
    W[Client web<br/>Streamlit + JWT]
  end
  D -- secret du bot + id Discord --> API
  T -- secret du bot + id Telegram --> API
  W -- JWT --> API
  subgraph Serveur
    API[API FastAPI<br/>identité, rôle, groupes<br/>quotas, filtres, budget 60 s] --> G
    G[Graphe LangGraph<br/>étape 3]
    G --> V[Analyse photo<br/>OCR local + qwen2.5vl]
    G --> R[RAG multimodal<br/>BGE + PGVector filtré par groupe<br/>Qwen2.5 via Ollama]
    G --> C[Vérification des citations<br/>règle des chiffres + modèle]
    G -- client MCP + jeton --> M[Serveur MCP<br/>historique, tickets<br/>contrôles d'accès]
    R --> DB[(PostgreSQL + PGVector)]
  end
  API -. /metrics .-> P[Prometheus] --> GF[Grafana]
  E[Évaluation 150 scénarios] -. résultats .-> ML[MLflow]
```

## 3. Flux d'une question (graphe LangGraph)

```mermaid
flowchart TD
  S([Question ou photo]) --> A{verifier_acces<br/>utilisateur et rôle connus ?}
  A -- non --> X([Refus])
  A -- oui --> I{Photo jointe ?}
  I -- oui --> V[analyser_image<br/>OCR local + VLM]
  V -- illisible --> Q([Demande de précision])
  V -- lisible --> R
  I -- non --> R[repondre<br/>recherche filtrée par groupe + réponse citée]
  R --> K[verifier_citations<br/>chaque citation soutient sa phrase ?]
  K --> E{Équipement cité ?}
  E -- oui --> H[consulter_historique<br/>MCP : historique + tickets ouverts]
  E -- non --> P
  H --> P[preparer_ticket<br/>un ticket est-il utile ?]
  P -- non --> O([Réponse])
  P -- oui --> U[[validation_humaine<br/>interruption]]
  U -- Approuver + empreinte du contenu --> CT[creer_ticket<br/>MCP + jeton d'approbation]
  U -- Modifier --> U
  U -- Refuser --> N([Annulé])
  CT --> O
```

Budgets par demande : 3 appels MCP, 6 appels modèle, 60 s (réglable).

## 4. Approbation d'un ticket

```mermaid
sequenceDiagram
  actor Tech as Technicien
  participant Bot as Bot Discord
  participant API as API FastAPI
  participant G as Graphe LangGraph
  participant MCP as Serveur MCP
  Tech->>Bot: /create_ticket P-101 ...
  Bot->>API: POST /tickets/drafts (secret + id Discord)
  API->>G: brouillon (rien n'est créé)
  G-->>API: brouillon + empreinte SHA-256 du contenu
  API-->>Bot: brouillon affiché avec les boutons
  Tech->>Bot: clic « Approuver »
  Bot->>API: POST /approve (empreinte affichée)
  API->>API: même empreinte ? auteur ou responsable ?
  API->>G: reprise après interruption
  G->>MCP: create_ticket(..., jeton d'approbation signé)
  MCP->>MCP: jeton valide ? groupe autorisé ? déjà créé ?
  MCP-->>Tech: ticket TCK-xxxx (une seule fois)
```

## 5. Données et droits

```mermaid
flowchart LR
  PDF[Manuel PDF] --> X[Extraction étape 2<br/>texte, tableaux, figures]
  X --> MD[Métadonnées par élément<br/>document_id, version, page,<br/>element_id, type d'équipement, groupes]
  MD --> IDX[(PGVector)]
  U[Utilisateur] --> GR[Groupes lus dans l'annuaire<br/>jamais fournis par le client]
  GR --> F[Filtre « groups » AVANT la recherche]
  IDX --> F --> RES[Passages autorisés seulement]
```

## 6. Analyse des risques

| Risque | Probabilité | Impact | Mesure | Vérifié par |
|---|---|---|---|---|
| Réponse inventée ou mal sourcée | moyenne (petit modèle) | élevé | réponse citée obligatoire, relance puis refus, citations retirées si non récupérées ou si elles ne soutiennent pas la phrase | tests test_rag, test_vision_citations_budget ; indicateur « citations soutenues » |
| Fuite d'un document d'un autre groupe | faible | élevé | filtre par groupe dans PGVector avant la recherche, groupes relus côté serveur | test_filtre_par_groupe_dans_pgvector ; 0 fuite sur 150 scénarios et avec les vrais manuels |
| Ticket créé sans accord | faible | élevé | interruption LangGraph, empreinte du contenu, jeton signé revérifié par le serveur MCP, idempotence | test_api_approval ; 0 ticket sans approbation |
| Injection de prompt (document, OCR, réponse MCP) | moyenne | élevé | données séparées des actions, filtres d'entrée et de sortie, texte OCR suspect écarté | 20 scénarios d'injection, tests d'injection OCR |
| Vol du jeton du bot ou des secrets | faible | élevé | `.env` ignoré par Git, masquage dans les journaux, jamais dans le code ni les prompts | test des journaux masqués |
| Usurpation d'identité sur la messagerie | faible | moyen | association par code à usage unique (10 min) ou script local ; compte non associé = 401 | test_api_access |
| Réponse trop lente | élevée sur processeur | moyen | budget de temps, message d'attente dans Discord, mesure p95 | évaluation (latence médiane et p95) |
| Photo floue ou ambiguë | élevée | moyen | contrôle de qualité, VLM, demande de précision | scénarios IMG-C |
| Manuels anciens ou en anglais | certaine | moyen | licence vérifiée, date visible dans la source, avertissement dans la fiche de limites | fiche de limites |
| Perte des données fictives (tickets, associations) | faible | faible | fichiers locaux, volumes Docker | — |
