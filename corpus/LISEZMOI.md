# Corpus MaintiDoc : règle de sélection

Décision de rim (1er janvier 2027, règle finale) : **uniquement des documents libres partout**,
c'est-à-dire à la fois aux États-Unis et dans les pays où une œuvre est protégée 70 ans après la mort
de l'auteur (Maroc, France). Les documents
sous conditions (manuels WEG « reproduction autorisée avec citation », dossiers éduscol sous
Creative Commons BY-NC-SA) ont été retirés, comme tous les manuels constructeurs « tous droits réservés ».

Deux preuves acceptées, notées dans la colonne `preuve_droits` de `manifest.csv` :

1. **mention dans le document** : manuels de l'US Army, « public property and not subject to copyright » ;
2. **statut légal vérifiable** : œuvre du gouvernement fédéral américain (17 U.S.C. § 105), ou ouvrage
   publié avant 1930 (domaine public aux États-Unis) **et** dont tous les auteurs sont morts avant 1956
   (libre au Maroc et en France). Chaque date de décès a une source dans `corpus/deces_auteurs.csv`.
   Une date de décès inconnue suffit à écarter le livre. Une œuvre d'entreprise ou collective sans
   auteur nommé est libre 70 ans après sa publication.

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

Doute restant, dit honnêtement : les manuels de l'armée et de la marine américaines sont libres aux
États-Unis par la loi américaine (17 U.S.C. § 105), qui ne vaut pas en dehors des États-Unis. Ces
manuels disent eux-mêmes qu'ils ne sont « pas soumis au droit d'auteur », sans limite de pays, et sont
diffusés sans restriction (« distribution is unlimited ») ; on les garde, mais ce point est une limite.

Matériel de tiers relevé dans les 30 documents et jugé compatible avec la règle : citations courtes
(Behrend cite Kapp, mort en 1922, et Sumec et Eichberg) ; données et planches fournies « by the
courtesy of » des constructeurs de 1889 et 1895 (Kapp, Thompson) : ce sont des personnes morales, et leurs
œuvres sont libres 70 ans après publication ; Hobart reprend ses propres articles.

## Documents écartés

`corpus/exclus.csv` liste les documents testés puis écartés, avec la phrase qui justifie l'exclusion
(matériel protégé signalé, aucune mention de droits, ou simple autorisation de diffusion).

Limite : les ouvrages d'avant 1930 décrivent une technologie ancienne (pompes à vapeur, dynamos à
courant continu). Ils restent utiles pour les principes (amorçage, cavitation, roulements, isolement),
mais une réponse qui s'appuie sur eux doit le signaler.
