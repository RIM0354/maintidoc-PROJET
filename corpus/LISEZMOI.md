# Corpus MaintiDoc : règle de sélection

Décision de rim (1er janvier 2027) : **uniquement des documents libres de droits**. Les documents
sous conditions (manuels WEG « reproduction autorisée avec citation », dossiers éduscol sous
Creative Commons BY-NC-SA) ont été retirés, comme tous les manuels constructeurs « tous droits réservés ».

Un document est gardé seulement si son propre texte le déclare libre : par exemple, page 2 des
manuels de l'US Army, « This manual has been prepared by or for the Government and, except to the
extent indicated below, is public property and not subject to copyright ». `scripts/check_rights.py`
relève ces phrases dans `corpus/rapport_droits.md` ; la colonne `verif_droits` de `manifest.csv` dit
si la clause a été lue.

Les PDF ne sont pas dans Git : `python scripts/download_corpus.py` les retélécharge depuis la source
officielle et contrôle leur empreinte SHA-256 (`manifest.lock.csv`).

Limite connue : ces documents sont en anglais, alors que les questions des techniciens sont en
français. La recherche et le reranker doivent donc être multilingues (BGE-M3, bge-reranker-v2-m3),
et les questions d'évaluation sont écrites en français.

## Documents écartés

`corpus/exclus.csv` liste les documents testés puis écartés, avec la phrase qui justifie l'exclusion
(matériel protégé signalé, aucune mention de droits, ou simple autorisation de diffusion).
