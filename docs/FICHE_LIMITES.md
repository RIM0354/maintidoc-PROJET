# Fiche de limites de MaintiDoc (cahier des charges V2, livrable 5)

## Ce que MaintiDoc fait
Aide documentaire pour techniciens de maintenance : réponses citant document, page et élément ; historique
des interventions et tickets via MCP ; brouillons de tickets créés seulement après approbation humaine.

## Ce que MaintiDoc ne fait pas
- Il **ne pilote aucun équipement** et n'envoie aucune commande à une machine.
- Il **ne garantit aucun diagnostic** et ne remplace pas un technicien habilité ni les consignes de sécurité du site (consignation, EPI).
- Il ne crée **aucun ticket sans clic d'approbation** de la personne qui l'a demandé.
- Il ne donne pas de pourcentage de confiance : les incertitudes sont écrites en mots.

## Données fictives
Équipements, historique, tickets et utilisateurs sont fictifs. En mode démo, les sources citées (`DEMO-*`) sont des textes
écrits pour la démonstration, pas des manuels.

## Limites connues
| Domaine | Limite | Conséquence |
|---|---|---|
| Corpus | 16 à 30 manuels anciens du domaine public (US Army, US Navy, livres d'avant 1930) | procédures et normes parfois dépassées ; vérifier la documentation du fabricant réel |
| Langue | manuels en anglais, questions en français | traduction implicite par le modèle, risque de contresens |
| Modèles | petits modèles locaux sur processeur (qwen2.5:3b, qwen2.5vl:3b) | réponses plus lentes (plusieurs minutes) et moins précises qu'avec un GPU |
| Photos | VLM de 3 milliards de paramètres | voyants, plaques et petits textes mal lus ; photo floue → demande de précision |
| Citations | la vérification automatique contrôle que la page citée a bien été récupérée | elle ne prouve pas que la page soutient la phrase : relecture humaine |
| Injection | filtres par motifs + séparation stricte données / actions | une formulation nouvelle peut passer le filtre ; elle ne peut toutefois déclencher aucune action |
| Identités | annuaire fictif dans un fichier, mots de passe de démo, quotas en mémoire | pas prévu pour plusieurs serveurs ni pour de vrais comptes ; redémarrage = quotas remis à zéro |
| Association Discord / Telegram | stockée dans `data/telegram_links.json` | perte du fichier = réassocier les comptes |
| Bot Telegram | jamais essayé sur les vrais serveurs Telegram | option ; le client testé en réel est Discord |
| Déploiement | Docker Compose local, API sur 127.0.0.1 | pas de HTTPS ni de mise en ligne publique (non demandé, et pas sans accord) |
| Évaluation | 150 scénarios exécutés avec la doublure, puis avec le vrai graphe et le vrai serveur MCP mais un RAG factice | prouve les règles d'accès, d'approbation et d'injection ; **pas** la qualité du RAG, à mesurer avec les vrais modèles |
| Filtrage des documents | le filtrage par groupe dépend de l'assistant RAG branché (le RAG de la partie 1 ne connaît pas encore les groupes) | avec le corpus réel, ajouter le groupe dans les métadonnées de chaque document |

## En cas de doute
La réponse « Pas de réponse sûre » ou « Précision nécessaire » est normale : MaintiDoc préfère s'abstenir
plutôt qu'inventer. Consulter alors le manuel du fabricant ou un responsable.
