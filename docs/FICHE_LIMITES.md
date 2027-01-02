# Fiche de limites de MaintiDoc (cahier des charges V2, livrable 5)

## Ce que MaintiDoc fait
Aide documentaire pour techniciens de maintenance : réponses citant document, page et élément, vérifiées ; analyse
de photo (OCR local + modèle de vision) avec demande de précision si la photo est illisible ; historique des
interventions et tickets via MCP ; brouillons de tickets créés seulement après approbation humaine.

## Ce que MaintiDoc ne fait pas (par conception)
- Il **ne pilote aucun équipement** et n'envoie aucune commande à une machine.
- Il **ne garantit aucun diagnostic** et ne remplace ni un technicien habilité ni les consignes de sécurité du site (consignation, EPI).
- Il ne crée **aucun ticket sans clic d'approbation** de l'auteur ou d'un responsable.
- Il ne donne pas de pourcentage de confiance : les incertitudes sont écrites en mots (faits sourcés, observations
  visuelles non sourcées, points à vérifier).

## Données fictives
Équipements, historique, tickets et utilisateurs sont fictifs. En mode démo, les sources citées (`DEMO-*`) sont des
textes écrits pour la démonstration, pas des manuels. En mode réel, seules des pages vraiment indexées sont citées.

## Limites qui restent, et pourquoi
| Domaine | Limite | Raison | Conséquence |
|---|---|---|---|
| Matériel | latence de plusieurs dizaines de secondes à quelques minutes par question (5 à 245 s mesurés), objectif p95 < 30 s non tenu | le PC n'a pas de GPU NVIDIA (processeur i7 seul) ; le cahier des charges cite un GPU de 24 Go comme cible | réponses lentes ; Discord affiche un message d'attente ; budget de temps réglable |
| Modèles | qwen2.5 3B et qwen2.5-VL 3B au lieu de Qwen2.5-VL-7B | le 7B ne tient pas en temps raisonnable sur ce processeur | réponses moins précises (une page citée fausse sur 9 mesures), plaques et petits textes mal lus |
| Corpus | manuels anciens du domaine public (US Army, US Navy, livres d'avant 1930), en anglais | règle de rim : seulement des documents libres partout | procédures parfois dépassées ; traduction implicite par le modèle |
| Réponses texte (évaluation réelle du 2 janv. 2027) | 22 scénarios réussis sur 35 (63 %) mais texte 0/6, image 2/6 ; 94 % d'abstentions ; 5,3 % des phrases jugées soutenues par leur citation ; Recall@5 0,50, nDCG@5 0,34, MRR@10 0,28 ; médiane environ 97 s, 6 dépassements du délai | le petit modèle (Qwen 3B) qui vérifie les citations en rejette aussi des justes ; processeur sans GPU | MaintiDoc s'abstient souvent au lieu de répondre ; sécurité intacte (accès 6/6, MCP et tickets 6/6, 0 fuite) |
| Vérification des citations | contrôle automatique (chiffres + modèle), pas une relecture humaine | pas de relecteur humain pour chaque réponse | une citation peut encore être imparfaite ; relire avant d'agir |
| Questions d'évaluation | écrites automatiquement depuis un passage (méthode de l'étape 2), relecture automatique | temps de relecture humaine non disponible | indicateurs à lire comme une mesure sur questions générées |
| Injection | filtres par motifs + séparation stricte données / actions | une formulation nouvelle peut passer un filtre | elle ne peut toutefois déclencher aucune action (approbation obligatoire) |
| Identités | annuaire fictif dans un fichier, quotas en mémoire | projet de démonstration, pas de vrais comptes | pas prévu pour plusieurs serveurs ; redémarrage = quotas remis à zéro |
| Demandes simultanées | l'agent garde le groupe de l'utilisateur en mémoire partagée : deux questions posées en même temps peuvent mélanger les droits | démonstration prévue pour une personne à la fois | « 0 fuite » mesuré une demande à la fois ; ajouter un verrou ou un agent par demande avant un usage à plusieurs |
| Déploiement | Docker Compose local, API sur 127.0.0.1, sans HTTPS ni mise en ligne | mise en ligne non demandée, et rien de public sans l'accord de rim | utilisable sur le poste local |
| Choix d'outils | PGVector au lieu de Qdrant, BGE-small au lieu de BGE-M3, pas de MinIO | la partie 1 impose PGVector et le tableau du prof l'autorise ; le V2 les donne comme « choix possibles » | choix expliqué, pas une fonction manquante |

## En cas de doute
La réponse « Pas de réponse sûre » ou « Précision nécessaire » est normale : MaintiDoc préfère s'abstenir plutôt
qu'inventer. Consulter alors le manuel du fabricant ou un responsable.
