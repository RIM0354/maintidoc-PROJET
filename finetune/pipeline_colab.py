"""Étape 2 (L2.3 à L2.5) sur le GPU de Colab : jeu d'adaptation de 800 à 1 500 triplets, entraînement, mesure.

Chaque étape écrit son résultat dans un fichier du dossier de travail : si Colab redémarre, on relance
la même cellule et elle reprend là où elle s'était arrêtée.

1. choisir_passages : passages utiles (texte, 300 à 2 000 caractères, pas de sommaire ni d'index),
   pris à tour de rôle dans chaque document pour que tous les documents soient représentés.
2. generer_questions : un LLM à poids ouverts (Qwen2.5-3B-Instruct) écrit une question en français
   à laquelle le passage répond (méthode InPars). Le passage est donc la bonne réponse.
3. encoder_corpus + filtrer_et_negatifs :
   - filtre InPars (entraînement seulement) : la recherche (BM25 ou BGE-M3) doit retrouver le passage
     dans ses 20 premiers. Au test, ces questions sont gardées et comptent comme des échecs de la
     recherche ; une mesure secondaire est aussi donnée sur les seules questions retrouvées ;
   - négatifs difficiles : les passages les mieux classés par la recherche (fusion RRF de BM25 et
     BGE-M3) qui ne sont pas le bon, pris dans les documents du même jeu (pas de fuite).
4. juger : contrôle automatique de chaque triplet par un modèle juge à poids ouverts plus gros
   (Qwen2.5-7B-Instruct, 4 bits) : le bon passage doit répondre à la question (probabilité de « yes »
   >= 0,5) et un négatif qui y répondrait aussi est retiré (faux négatif). Contrôle automatique,
   non relu à la main.
5. figer : jeux train / test découpés PAR DOCUMENT, empreintes SHA-256 écrites avant l'entraînement.
6. entrainer : CrossEncoder bge-reranker-v2-m3, BinaryCrossEntropyLoss, 2 epochs, lr 2e-5.
7. mesurer : sur le test, BM25 + BGE-M3 sur tout le corpus, fusion RRF (= sans reranker), puis les
   20 premiers reclassés par le reranker d'origine et par le reranker adapté. Recall@5, MRR@10,
   nDCG@5, test de randomisation apparié.
"""
import hashlib
import json
import math
import random
import re
import time
from collections import defaultdict
from pathlib import Path

from finetune.dataset import BM25, TEST_DOCUMENTS, split_of
from finetune.metrics import evaluate, ndcg_at, paired_randomization_test
from maintidoc.fusion import rrf

GEN_MODEL = "Qwen/Qwen2.5-3B-Instruct"
JUDGE_MODEL = "Qwen/Qwen2.5-7B-Instruct"
DENSE_MODEL = "BAAI/bge-m3"
RERANKER = "BAAI/bge-reranker-v2-m3"
SEED = 0
SEUIL_JUGE = 0.5          # fixé avant de voir les résultats
CANDIDATS_RERANK = 20     # protocole : les 20 premiers de la fusion sont reclassés
PROMPT_VERSION = "qgen_v2_colab"

PROMPT = """Tu prépares un jeu d'évaluation pour un assistant de maintenance industrielle.
Voici un extrait d'un document technique ({equipment}) :
---
{text}
---
Écris UNE question précise, en français, telle qu'un technicien de maintenance la poserait,
à laquelle cet extrait répond clairement. La question doit se comprendre sans voir l'extrait
(ne dis pas « selon l'extrait », « ce document » ou « ci-dessus »). Si l'extrait ne contient
aucune information utile à la maintenance (sommaire, mentions légales, adresse, index), réponds "AUCUNE".
Réponds uniquement en JSON : {{"question": "...", "reponse_courte": "..."}}"""

JUGE = """Passage from a technical document:
---
{text}
---
Question (in French): {question}

Does this passage contain the information needed to answer the question? Answer only yes or no."""


# ---------- outils ----------

def lire_jsonl(path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    out = []
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:  # dernière ligne coupée par un arrêt brutal
                pass
    return out


def sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def passage_utile(p: dict) -> bool:
    """Texte courant : ni sommaire, ni index, ni page de titre, ni bruit d'OCR."""
    t = p.get("text", "")
    if p.get("type") != "text" or not 300 <= len(t) <= 2000:
        return False
    lettres = sum(c.isalpha() for c in t)
    chiffres = sum(c.isdigit() for c in t)
    if lettres / len(t) < 0.6 or chiffres / len(t) > 0.15:
        return False
    if len(re.findall(r"\.{4,}", t)) >= 3:  # lignes de sommaire « Chapitre ....... 12 »
        return False
    mots = re.findall(r"[A-Za-zÀ-ÿ]{2,}", t)
    return len(mots) >= 40 and sum(len(m) for m in mots) / len(mots) >= 3.5


# ---------- 1. choix des passages ----------

def choisir_passages(passages: list[dict], total: int = 1700, par_document: int = 110, seed: int = SEED) -> list[int]:
    par_doc = defaultdict(list)
    for i, p in enumerate(passages):
        if passage_utile(p):
            par_doc[p["document_id"]].append(i)
    rnd = random.Random(seed)
    listes = []
    for doc in sorted(par_doc):
        idx = par_doc[doc][:]
        rnd.shuffle(idx)
        listes.append(idx[:par_document])
    file = [v[k] for k in range(max(map(len, listes), default=0)) for v in listes if k < len(v)]
    return file[:total]


# ---------- 2. génération ----------

def _extraire_json(texte: str) -> dict | None:
    m = re.search(r"\{.*\}", texte, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    q = (data.get("question") or "").strip()
    if not q or "AUCUNE" in q.upper() or len(q) < 15 or not q.endswith("?"):
        return None
    if re.search(r"(extrait|ce document|ci-dessus|ce passage|ce texte)", q, re.I):
        return None
    return {"question": q, "reponse_courte": str(data.get("reponse_courte") or "").strip()}


def generer_questions(passages, idxs, sortie, batch=24, model_name=GEN_MODEL, log_every=10):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    sortie = Path(sortie)
    fait = {r["positive_id"] for r in lire_jsonl(sortie)} | {r["positive_id"] for r in lire_jsonl(str(sortie) + ".rejets")}
    a_faire = [i for i in idxs if passages[i]["element_id"] not in fait]
    print(f"{len(idxs) - len(a_faire)} passages déjà traités, {len(a_faire)} à faire")
    if not a_faire:
        return
    tok = AutoTokenizer.from_pretrained(model_name, padding_side="left")
    model = AutoModelForCausalLM.from_pretrained(model_name, torch_dtype=torch.float16, device_map="cuda")
    t0 = time.perf_counter()
    with open(sortie, "a", encoding="utf-8") as out, open(str(sortie) + ".rejets", "a", encoding="utf-8") as rej:
        for b in range(0, len(a_faire), batch):
            lot = a_faire[b:b + batch]
            prompts = [tok.apply_chat_template(
                [{"role": "user", "content": PROMPT.format(text=passages[i]["text"][:2000],
                                                           equipment=passages[i].get("equipment_type", ""))}],
                tokenize=False, add_generation_prompt=True) for i in lot]
            enc = tok(prompts, return_tensors="pt", padding=True).to("cuda")
            with torch.no_grad():
                gen = model.generate(**enc, max_new_tokens=128, do_sample=False, pad_token_id=tok.eos_token_id)
            textes = tok.batch_decode(gen[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)
            for i, t in zip(lot, textes):
                p = passages[i]
                g = _extraire_json(t)
                if g is None:
                    rej.write(json.dumps({"positive_id": p["element_id"], "brut": t[:300]}, ensure_ascii=False) + "\n")
                    continue
                out.write(json.dumps({**g, "positive_id": p["element_id"], "document_id": p["document_id"],
                                      "equipment_type": p.get("equipment_type"),
                                      "generateur": f"{model_name} / {PROMPT_VERSION}"}, ensure_ascii=False) + "\n")
            out.flush(); rej.flush()
            if (b // batch) % log_every == 0:
                print(f"{b + len(lot)}/{len(a_faire)} passages, {time.perf_counter() - t0:.0f} s")
    del model
    torch.cuda.empty_cache()


# ---------- 3. recherche, filtre InPars, négatifs difficiles ----------

def encoder_corpus(passages, cache, model_name=DENSE_MODEL):
    import numpy as np
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(model_name, device="cuda", model_kwargs={"torch_dtype": "float16"})
    model.max_seq_length = 1024  # mémoire du T4
    cache = Path(cache)
    if cache.exists() and np.load(cache, mmap_mode="r").shape[0] == len(passages):
        emb = np.load(cache)
    else:
        emb = model.encode([p["text"] for p in passages], batch_size=16, normalize_embeddings=True,
                           show_progress_bar=True, convert_to_numpy=True).astype("float32")
        np.save(cache, emb)
    return model, emb


class Recherche:
    """BM25 + BGE-M3 sur tout le corpus, fusion RRF (k = 60) : c'est la recherche « sans reranker »."""

    def __init__(self, passages, dense_model, emb):
        self.passages, self.dense_model, self.emb = passages, dense_model, emb
        self.bm25 = BM25([p["text"] for p in passages])

    def chercher(self, questions: list[str], k: int = 50):
        import numpy as np

        qemb = self.dense_model.encode(questions, batch_size=16, normalize_embeddings=True, convert_to_numpy=True)
        sims = qemb.astype("float32") @ self.emb.T
        out = []
        for n, q in enumerate(questions):
            dense = list(np.argsort(-sims[n])[:k])
            bm = [i for i, _ in self.bm25.search(q, top_k=k)]
            fus = [i for i, _ in rrf([bm, dense])][:k]
            out.append({"bm25": bm, "dense": [int(i) for i in dense], "rrf": [int(i) for i in fus]})
        return out


def filtrer_et_negatifs(passages, questions, recherche, n_neg=3, filtre_k=20):
    pos_of = {p["element_id"]: i for i, p in enumerate(passages)}
    res = recherche.chercher([q["question"] for q in questions])
    gardes, stats = [], defaultdict(int)
    for q, r in zip(questions, res):
        i = pos_of.get(q["positive_id"])
        if i is None:
            stats["passage_absent"] += 1
            continue
        pos, jeu = passages[i], split_of(passages[i]["document_id"])
        trouve = i in r["bm25"][:filtre_k] or i in r["dense"][:filtre_k]
        if not trouve:
            stats[f"hors_top{filtre_k}_{jeu}"] += 1
            if jeu == "train":  # filtre InPars pour l'entraînement seulement : au test, on garde les
                continue        # questions que la recherche rate (sinon les mesures seraient trop optimistes)
        negs = []
        for j in r["rrf"]:
            p = passages[j]
            if j == i or split_of(p["document_id"]) != jeu:
                continue
            if p["document_id"] == pos["document_id"] and p["page"] == pos["page"]:
                continue
            if p["text"].strip() == pos["text"].strip():
                continue
            negs.append(j)
            if len(negs) == n_neg + 2:  # 2 de réserve, au cas où le juge en retire
                break
        if not negs:
            stats["sans_negatif"] += 1
            continue
        gardes.append({**q, "split": jeu, "negative_ids": [passages[j]["element_id"] for j in negs],
                       "rang_rrf_positif": (r["rrf"].index(i) + 1) if i in r["rrf"] else None,
                       "retrouve_par_recherche": trouve})
    stats["gardes"] = len(gardes)
    return gardes, dict(stats)


# ---------- 4. contrôle automatique par un modèle juge ----------

def charger_juge(model_name=JUDGE_MODEL):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    tok = AutoTokenizer.from_pretrained(model_name, padding_side="left")
    model = AutoModelForCausalLM.from_pretrained(
        model_name, device_map="cuda",
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_compute_dtype=torch.float16,
                                               bnb_4bit_quant_type="nf4"))
    oui = sorted({tok.encode(w, add_special_tokens=False)[0] for w in ("yes", "Yes", " yes", " Yes")})
    non = sorted({tok.encode(w, add_special_tokens=False)[0] for w in ("no", "No", " no", " No")})
    return tok, model, oui, non


def proba_oui(juge, paires: list[tuple[str, str]], batch=8) -> list[float]:
    """Probabilité que le passage réponde à la question, lue sur le premier mot de la réponse du juge."""
    import torch

    tok, model, oui, non = juge
    out = []
    for b in range(0, len(paires), batch):
        prompts = [tok.apply_chat_template([{"role": "user", "content": JUGE.format(text=t[:1500], question=q)}],
                                           tokenize=False, add_generation_prompt=True) for q, t in paires[b:b + batch]]
        enc = tok(prompts, return_tensors="pt", padding=True).to("cuda")
        with torch.no_grad():
            logits = model(**enc, logits_to_keep=1).logits[:, -1, :].float()
        lo = torch.logsumexp(logits[:, oui], dim=1)
        ln = torch.logsumexp(logits[:, non], dim=1)
        out += torch.sigmoid(lo - ln).tolist()
    return out


def juger(passages, triplets, juge, sortie, n_neg=3, seuil=SEUIL_JUGE):
    sortie = Path(sortie)
    deja = {r["positive_id"]: r for r in lire_jsonl(sortie)}
    texte = {p["element_id"]: p["text"] for p in passages}
    a_faire = [t for t in triplets if t["positive_id"] not in deja]
    print(f"{len(deja)} triplets déjà jugés, {len(a_faire)} à juger")
    t0 = time.perf_counter()
    with open(sortie, "a", encoding="utf-8") as out:
        for b in range(0, len(a_faire), 64):
            lot = a_faire[b:b + 64]
            paires, ou = [], []
            for k, t in enumerate(lot):
                paires.append((t["question"], texte[t["positive_id"]])); ou.append((k, None))
                for n in t["negative_ids"]:
                    paires.append((t["question"], texte[n])); ou.append((k, n))
            ps = proba_oui(juge, paires)
            res = [{"pos": None, "neg": {}} for _ in lot]
            for (k, n), p in zip(ou, ps):
                if n is None:
                    res[k]["pos"] = p
                else:
                    res[k]["neg"][n] = p
            for t, r in zip(lot, res):
                negs = [n for n in t["negative_ids"] if r["neg"][n] < seuil][:n_neg]
                ok = r["pos"] >= seuil and len(negs) > 0
                out.write(json.dumps({**t, "negative_ids": negs, "juge_p_positif": round(r["pos"], 4),
                                      "juge_p_negatifs": {n: round(v, 4) for n, v in r["neg"].items()},
                                      "decision": "valide" if ok else "rejete",
                                      "verifie_par": f"controle automatique ({JUDGE_MODEL}, seuil {seuil}), non relu a la main"}, ensure_ascii=False) + "\n")
            out.flush()
            print(f"{b + len(lot)}/{len(a_faire)} jugés, {time.perf_counter() - t0:.0f} s")


# ---------- 5. jeux figés ----------

def figer(passages, juges, dossier):
    dossier = Path(dossier)
    texte = {p["element_id"]: p["text"] for p in passages}
    valides = [t for t in juges if t["decision"] == "valide"]
    gel = {"methode": "génération Qwen2.5-3B, filtre InPars, négatifs RRF(BM25, BGE-M3) du même jeu, contrôle automatique par Qwen2.5-7B-Instruct (non relu à la main)",
           "documents_test": sorted(TEST_DOCUMENTS)}
    for jeu in ("train", "test"):
        rows = sorted((t for t in valides if t["split"] == jeu), key=lambda t: t["positive_id"])
        path = dossier / f"{jeu}.jsonl"
        with open(path, "w", encoding="utf-8") as f:
            for n, t in enumerate(rows, 1):
                f.write(json.dumps({"id": f"{jeu}{n:05d}", "query": t["question"], "positive": texte[t["positive_id"]],
                                    "negatives": [texte[x] for x in t["negative_ids"]], "positive_id": t["positive_id"],
                                    "negative_ids": t["negative_ids"], "document_id": t["document_id"],
                                    "verifie_par": t["verifie_par"],
                                    "retrouve_par_recherche": t.get("retrouve_par_recherche", True)}, ensure_ascii=False) + "\n")
        gel[jeu] = {"n": len(rows), "sha256": sha256(path), "documents": sorted({t["document_id"] for t in rows})}
    assert not set(gel["train"]["documents"]) & set(gel["test"]["documents"]), "fuite : document dans les deux jeux"
    (dossier / "jeux_figes.json").write_text(json.dumps(gel, indent=2, ensure_ascii=False), encoding="utf-8")
    return gel


# ---------- 7. mesure ----------

def mesurer(passages, test_rows, recherche, rerankers: dict):
    """rerankers : nom -> CrossEncoder (ou None pour « sans reranker »)."""
    ids = [p["element_id"] for p in passages]
    qrels = {r["query"]: {r["positive_id"]} for r in test_rows}
    qs = list(qrels)
    res = recherche.chercher(qs)
    runs = {"bm25": {}, "dense": {}, "rrf (sans reranker)": {}}
    for q, r in zip(qs, res):
        runs["bm25"][q] = [ids[i] for i in r["bm25"]]
        runs["dense"][q] = [ids[i] for i in r["dense"]]
        runs["rrf (sans reranker)"][q] = [ids[i] for i in r["rrf"]]
    durees = {}
    for nom, ce in rerankers.items():
        t0 = time.perf_counter()
        runs[nom] = {}
        for q, r in zip(qs, res):
            cands = r["rrf"][:CANDIDATS_RERANK]
            scores = ce.predict([(q, passages[i]["text"]) for i in cands], batch_size=32, show_progress_bar=False)
            ordre = [c for _, c in sorted(zip(scores, cands), key=lambda x: -x[0])]
            runs[nom][q] = [ids[i] for i in ordre] + [ids[i] for i in r["rrf"][CANDIDATS_RERANK:]]
        durees[nom] = round(time.perf_counter() - t0, 1)
    resultats = {nom: evaluate(run, qrels) for nom, run in runs.items()}
    # mesure secondaire : seulement les questions que la recherche retrouvait dans ses 20 premiers
    qrels_trouves = {r["query"]: {r["positive_id"]} for r in test_rows if r.get("retrouve_par_recherche", True)}
    resultats_trouves = {nom: evaluate(run, qrels_trouves) for nom, run in runs.items()}
    noms = list(rerankers)
    tests = {}
    if len(noms) == 2:
        a = [ndcg_at(runs[noms[1]][q], qrels[q]) for q in qs]
        b = [ndcg_at(runs[noms[0]][q], qrels[q]) for q in qs]
        tests[f"p_ndcg5_{noms[1]}_vs_{noms[0]}"] = paired_randomization_test(a, b)
        a = [ndcg_at(runs[noms[1]][q], qrels[q]) for q in qs]
        b = [ndcg_at(runs["rrf (sans reranker)"][q], qrels[q]) for q in qs]
        tests[f"p_ndcg5_{noms[1]}_vs_sans_reranker"] = paired_randomization_test(a, b)
    rangs = []
    for r in test_rows:
        q, pid = r["query"], r["positive_id"]
        rangs.append({"id": r["id"], **{nom: (run[q].index(pid) + 1 if pid in run[q] else None) for nom, run in runs.items()}})
    return {"resultats": resultats, "resultats_questions_retrouvees": resultats_trouves, "tests_randomisation": tests, "durees_rerank_s": durees,
            "n_questions": len(qs), "candidats_reclasses": CANDIDATS_RERANK, "rangs_par_question": rangs}
