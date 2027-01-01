# Premier passage de relecture (non retenu comme vérifié)

- Date : 1er janvier 2027, de 18:20:12 à 18:21:24 (72 secondes).
- Relu par : rim. Décisions : 42 « valide », 0 « corrige », 0 « rejete », aucun faux négatif coché.
- Durée moyenne : environ 1,7 seconde par question, trop peu pour lire le passage.
- Contrôle : plusieurs « bons passages » validés ne répondaient pas à la question (table des matières,
  sommaire, texte sur un autre sujet : q00013, q00018, q00045, q00046, etc.).
- Décision : ce passage n'est pas utilisé comme relecture humaine vérifiée. Le fichier brut est gardé
  sur le PC (finetune/relectures_passe1_rapide.jsonl, SHA-256
  0C6DE2F2F1526EE142623BBB6E0253E22E33C4319C35DDABC040B394C98AC153).
- Ensuite : les 51 candidats ont été relus par une IA (finetune/relectures_ia.jsonl, statut « ia »,
  utilisé seulement pour l'entraînement), et rim relit le jeu de test (finetune/relectures.jsonl).
