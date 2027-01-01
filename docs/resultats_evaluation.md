# Résultats d'évaluation (exécution réelle du 2027-01-01 14:37)

Machine : Windows AMD64, Intel64 Family 6 Model 142 Stepping 12, GenuineIntel · LLM : `qwen2.5:3b` · embeddings : `BAAI/bge-small-en-v1.5`

Ce fichier est produit par `python scripts/evaluate.py` : les réponses ne sont pas retouchées.

## Q1. How many attention heads does the base Transformer use?

Réponse attendue : 8 têtes (h = 8) (page(s) [5])

**RAG** (9.5 s) · sources récupérées (txt/tab/img + page) txt5 txt1 txt8 txt2 tab9 tab8 img4 img3 · bonne page trouvée : oui · images/tableaux cités : aucun

> Le base Transformer utilise 8 attention heads, comme indiqué dans la section 3.2.3 du contexte, qui dit : "In this work we employ h = 8 parallel attention layers, or heads."

**Agent** (69.3 s) · outils : search_documents('Transformer attention heads') · images/tableaux cités : aucun

> Based on the information provided in the document, the base Transformer uses 8 parallel attention layers, or heads. Each head has a dimension of dk = dv = dmodel/h, where dmodel is 512 for the base Transformer. 
> 
> [3] (p. 5, text) The Transformer uses multi-head attention in three different ways, including in the encoder-decoder attention layers where each position in the decoder can attend to all positions in the input sequence. 
> 
> Therefore, the base Transformer uses 8 attention heads.

## Q2. What BLEU score does the big model reach on English-to-German?

Réponse attendue : 28.4 BLEU (Table 2) (page(s) [8])

**RAG** (111.0 s) · sources récupérées (txt/tab/img + page) txt8 txt8 txt9 txt9 tab8 tab9 img3 img4 · bonne page trouvée : oui · images/tableaux cités : aucun

> Le grand modèle (Transformer (big)) atteint un score de BLEU de 28.4 sur le task de traduction en allemand de l'anglais (WMT 2014 English-to-German translation task). Cela est mentionné dans les résultats de la section 6.1 du texte de référence [1].

**Agent** (83.6 s) · outils : search_documents('BLEU score English-to-German big model') · images/tableaux cités : aucun

> Based on the information found in the document, the big model reaches a BLEU score of 28.4 on the English-to-German translation task. This score was achieved on the WMT 2014 English-to-German translation task, outperforming all previously published single models by more than 2.0 BLEU points.

## Q3. Which figure shows the Transformer architecture?

Réponse attendue : Figure 1, page 3 (page(s) [3])

**RAG** (98.7 s) · sources récupérées (txt/tab/img + page) txt9 txt1 txt3 txt2 tab9 tab8 img3 img4 img4 · bonne page trouvée : oui · images/tableaux cités : image p. 3 (Figure 1: The Transformer - model architecture.)

> [7] (page 3, image)

**Agent** (42.2 s) · outils : search_images('Transformer architecture') · images/tableaux cités : image p. 3 (Figure 1: The Transformer - model architecture.)

> The figure showing the Transformer architecture is [1] (p. 3, image) Figure 1: The Transformer - model architecture.

## Q4. What is the complexity per layer of self-attention compared to recurrent layers?

Réponse attendue : O(n²·d) contre O(n·d²) (Table 1) (page(s) [6])

**RAG** (152.1 s) · sources récupérées (txt/tab/img + page) txt6 txt6 txt5 txt7 tab6 tab8 img4 img4 img3 · bonne page trouvée : oui · images/tableaux cités : aucun

> La complexité par couche de la couche de self-attention est de O(n² · d) tandis que celle des couches récurrentes est de O(n · d²). Selon le tableau 1 de la page 6, la couche de self-attention nécessite O(1) opérations séquentielles, contrairement aux couches récurrentes qui nécessitent O(n) opérations séquentielles. Cela signifie que pour des séquences de longueur n et des dimensions de représentation d, la couche de self-attention est plus rapide que la couche récurrente lorsque n est inférieur à d, ce qui est souvent le cas avec les représentations de mots comme celles utilisées par les modèles de traduction en machine, comme les représentations word-piece [31] et byte-pair [25].

**Agent** (110.6 s) · outils : search_documents('complexity self-attention recurrent layers') · images/tableaux cités : aucun

> Based on the information provided in the document, the complexity per layer for self-attention is \(O(n^2 \cdot d)\), where \(n\) is the sequence length and \(d\) is the representation dimension. For recurrent layers, the complexity per layer is \(O(n \cdot d^2)\).
> 
> [1] (p. 6, text) The complexity per layer for self-attention is \(O(n^2 \cdot d)\), while for recurrent layers, it is \(O(n \cdot d^2)\).

## Q5. How long was the big model trained, and on what hardware?

Réponse attendue : 3,5 jours sur 8 GPU P100 (page(s) [7])

**RAG** (127.8 s) · sources récupérées (txt/tab/img + page) txt8 txt7 txt8 txt7 tab8 tab6 img3 img4 · bonne page trouvée : oui · images/tableaux cités : aucun

> The big model was trained for 3.5 days on 8 NVIDIA P100 GPUs. [3]

**Agent** (182.5 s) · outils : search_documents('big model training duration hardware'), search_tables('big model training duration hardware'), search_images('big model training duration hardware') · images/tableaux cités : aucun

> The big model was trained for 3.5 days on 8 P100 GPUs. The hardware used for training was NVIDIA P100 GPUs.

## Q6. Quelle est la dimension d_model du modèle de base ?

Réponse attendue : 512 (page(s) [3, 5])

**RAG** (149.6 s) · sources récupérées (txt/tab/img + page) txt9 txt8 txt3 txt5 tab8 tab9 img3 img4 · bonne page trouvée : oui · images/tableaux cités : aucun

> La dimension d_model du modèle de base est de 512. Cela peut être trouvé dans la ligne (A) de la Table 3, où la colonne "dmodel" est indiquée comme 512.

**Agent** (24.3 s) · outils : aucun · images/tableaux cités : aucun

> Je ne trouve pas d'information directement sur la dimension d_model dans les données fournies. Veuillez vérifier si cette information est présente dans les tableaux ou les tableaux annexes du document.

## Q7. What is the recommended oil change interval for a hydraulic pump?

Réponse attendue : absent du document : doit le dire (page(s) aucune)

**RAG** (149.7 s) · sources récupérées (txt/tab/img + page) txt8 txt8 txt9 txt8 tab9 tab8 img4 img3 · bonne page trouvée : — · images/tableaux cités : aucun

> Le contexte fourni ne contient aucune information sur l'interval entre deux changements d'huile pour un pompier hydraulique. Il ne fait référence ni à l'interval d'entretien ni aux spécifications techniques des pompes hydrauliques.

**Agent** (181.7 s) · outils : search_documents('oil change interval hydraulic pump'), search_documents('recommended oil change interval hydraulic pump') · images/tableaux cités : aucun

> None of the provided tables, documents, or images contain information specifically about the recommended oil change interval for a hydraulic pump. Let's try searching for this information directly.
> 

## Photo jointe

Image : `data/images/page03_img1.png` · question : What does this diagram show? Which part of the document describes it?

Description par le modèle vision (234.9 s) :

> The figure depicts a neural network architecture, specifically a transformer model. It includes components such as positional encoding, input embedding, multi-head attention, feed-forward layers, and output embedding. Arrows indicate the flow of data through the network, with labels such as "Add & Norm," "Feed Forward," and "Linear" indicating specific operations. The model processes inputs and outputs, with the final step involving a softmax layer to produce probabilities.

Figures proches selon CLIP (image -> image) : [{'page': 3, 'legende': 'Figure 1: The Transformer - model architecture.', 'similarite': 1.0}, {'page': 4, 'legende': 'Figure 2: (left) Scaled Dot-Product Attention. (right) Multi-Head Attention consists of several', 'similarite': 0.789}]

Réponse RAG (148.2 s), pages [3, 5, 2, 2, 8, 6, 3, 4, 4] :

> Le diagramme décrit dans le contexte est celui de la Figure 1, page 3, qui montre l'architecture du Transformer. Cette figure inclut des composants tels que l'encodage des positions, l'encodage d'entrée, l'attention multi-head, les couches de feed-forward et l'encodage de sortie. Les flèches indiquent le flux de données à travers le réseau, avec des étiquettes comme "Add & Norm", "Feed Forward", et "Linear" indiquant des opérations spécifiques. Le modèle traite les entrées et les sorties, avec la dernière étape impliquant une couche de softmax pour produire des probabilités.
