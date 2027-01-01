# Corpus MaintiDoc : règle de sélection

Décision de rim (1er janvier 2027) : **uniquement des documents libres de droits**. Les documents
sous conditions (manuels WEG « reproduction autorisée avec citation », dossiers éduscol sous
Creative Commons BY-NC-SA) ont été retirés, comme tous les manuels constructeurs « tous droits réservés ».

Deux preuves acceptées, notées dans la colonne `preuve_droits` de `manifest.csv` :

1. **mention dans le document** : manuels de l'US Army, « public property and not subject to copyright » ;
2. **statut légal vérifiable** : œuvre du gouvernement fédéral américain (17 U.S.C. § 105), ou ouvrage
   publié avant 1930 (domaine public aux États-Unis), avec le statut donné par Internet Archive.
   Quand la date de décès de tous les auteurs est connue et antérieure à 1956, l'ouvrage est aussi
   dans le domaine public dans les pays à 70 ans après le décès (Maroc, France) ; sinon c'est indiqué.

Un document qui contient du matériel protégé signalé (norme IEEE reproduite, « reprinted with
permission »...) est écarté. Pour la règle 1, un document est gardé seulement si son propre texte le déclare libre : par exemple, page 2 des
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

Limite : les ouvrages d'avant 1930 décrivent une technologie ancienne (pompes à vapeur, dynamos à
courant continu). Ils restent utiles pour les principes (amorçage, cavitation, roulements, isolement),
mais une réponse qui s'appuie sur eux doit le signaler.
