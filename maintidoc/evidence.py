"""Vérification des citations : une citation doit pointer vers un élément récupéré ET SOUTENIR la phrase.

Cahier des charges V2, §4 (« une citation doit pointer vers une page ou une figure réellement récupérée et
soutenir l'affirmation ») et §10 (objectif : au moins 90 % de citations qui soutiennent l'affirmation).

Deux contrôles, dans cet ordre :
1. Règle des chiffres (sans modèle, toujours) : chaque nombre d'une phrase citée doit figurer dans un passage
   qu'elle cite. Attrape le cas le plus grave : un chiffre faux attribué à un manuel.
2. Vérification par le modèle (prompt versionné prompts/evidence_check_v1.yaml), en un seul appel pour toute
   la réponse, s'il reste du budget. Sans modèle ou sans budget, on l'écrit dans les incertitudes.
Une citation non soutenue est retirée ; s'il n'en reste aucune, la réponse passe en abstention.
"""
import json
import os
import re

from maintidoc.budget import BudgetExceeded, charge, remaining
from maintidoc.prompts import load_prompt

MARK_RE = re.compile(r"\[(\d+)\]")
# nombre isolé : pas collé à une lettre, un crochet, un tiret ou une barre (« TM 5-692-2 », « P-101 », « 3/4 »)
NUM_RE = re.compile(r"(?<![\w\[\-/])(\d+(?:[.,]\d+)?)(?![\w\]\-/]|[.,]\d)")
LIST_RE = re.compile(r"(?m)^\s*\d+[.)]\s")                        # « 1. », « 2) » en début de ligne
DOC_RE = re.compile(r"\b(?:TM|FM|NAVEDTRA|USARMY)[\s-]*[\dA-Z][\w-]*", re.IGNORECASE)   # identifiants de manuels
WORDS = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
SENT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
PASSAGE_CHARS = 900


def _norm(n: str) -> str:
    return n.replace(",", ".").rstrip("0").rstrip(".") if ("," in n or "." in n) else n


def claims(answer: str) -> list[tuple[str, list[int]]]:
    """Phrases qui portent au moins une marque [n], avec leurs numéros."""
    out = []
    for s in SENT_RE.split(answer):
        refs = [int(r) for r in MARK_RE.findall(s)]
        if refs:
            out.append((s.strip(), refs))
    return out


def numbers_of(text: str) -> set[str]:
    text = DOC_RE.sub(" ", LIST_RE.sub(" ", MARK_RE.sub(" ", text)))
    text = re.sub(r"\(p\.\s*\d+\)|\bp\.\s*\d+|\bpage\s+\d+", " ", text, flags=re.IGNORECASE)  # pages citées
    return {_norm(n) for n in NUM_RE.findall(text)}


def passage_numbers(text: str) -> set[str]:
    """Nombres d'un passage, y compris écrits en lettres anglaises (« three » = 3) et collés à une unité."""
    nums = {_norm(x) for x in re.findall(r"\d+(?:[.,]\d+)?", text)}
    return nums | {WORDS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in WORDS}


def rule_check(answer: str, passages: dict[int, str]) -> dict[int, str]:
    """{ref: raison} pour chaque citation contredite par la règle des chiffres."""
    bad = {}
    for sentence, refs in claims(answer):
        nums = numbers_of(sentence)
        if not nums:
            continue
        known = set().union(*(passage_numbers(passages.get(r, "")) for r in refs))
        missing = nums - known
        if missing:
            for r in refs:
                bad[r] = f"chiffre(s) {', '.join(sorted(missing))} absent(s) du passage cité"
    return bad


class LlmEvidenceChecker:
    """Vérifie tous les couples (phrase, passage) de la réponse en un seul appel au modèle."""

    def __init__(self, model=None):
        if model is None:
            import os

            from langchain_ollama import ChatOllama

            model = ChatOllama(model=os.getenv("LLM_MODEL", "qwen2.5:3b"), temperature=0, format="json")
        self.model, self.prompt = model, load_prompt("evidence_check_v1")

    def __call__(self, answer: str, passages: dict[int, str]) -> dict[int, tuple[bool, str]]:
        pairs = []
        for sentence, refs in claims(answer):
            for r in refs:
                if r in passages:
                    pairs.append(f"ref {r}\nphrase : {MARK_RE.sub('', sentence).strip()}\n"
                                 f"passage : {passages[r][:PASSAGE_CHARS]}")
        if not pairs:
            return {}
        charge("vérification des citations")
        msg = self.model.invoke([("system", self.prompt["system"]),
                                 ("user", self.prompt["user"].format(pairs="\n\n".join(pairs)))])
        data = json.loads(getattr(msg, "content", msg))
        res: dict[int, tuple[bool, str]] = {}
        for c in data.get("checks", []):
            r = int(c["ref"])
            ok = bool(c.get("supported")) and res.get(r, (True, ""))[0]   # non soutenue si une phrase échoue
            res[r] = (ok, str(c.get("reason", ""))[:200])
        return res


def verify(output: dict, evidence: list[dict], checker=None) -> dict:
    """Retire les citations non soutenues. `evidence` = [{ref, document_id, page, element_id, text}]."""
    out = dict(output)
    if not evidence or not out.get("citations"):
        return out
    answer = out.get("answer", "")
    passages = {e["ref"]: e.get("text", "") for e in evidence}
    key = lambda e: (e["document_id"], e["page"], e["element_id"])
    bad = rule_check(answer, passages)
    method = ["chiffres"]
    # MAINTIDOC_EVIDENCE_MODE : « strict » (défaut, chiffres publiés) retire toute citation refusée ;
    # « signaler » garde une citation que seul le modèle conteste (règle des chiffres respectée), avec un avertissement.
    signal = os.getenv("MAINTIDOC_EVIDENCE_MODE", "strict") == "signaler"
    doubtful: dict[int, str] = {}
    if checker is not None:
        if remaining() == 0:
            out.setdefault("uncertainties", []).append(
                "Citations vérifiées par la règle des chiffres seulement (budget de 6 appels modèle atteint).")
        else:
            try:
                for r, (ok, why) in checker(answer, passages).items():
                    if not ok and r not in bad:
                        if signal:
                            doubtful[r] = why or "le passage ne soutient pas la phrase"
                        else:
                            bad[r] = why or "le passage ne soutient pas la phrase"
                method.append("modèle")
            except BudgetExceeded:
                out.setdefault("uncertainties", []).append("Vérification par le modèle non faite (budget atteint).")
            except Exception:   # modèle injoignable, JSON invalide : on garde la règle des chiffres
                out.setdefault("uncertainties", []).append("Vérification par le modèle indisponible : règle des chiffres seule.")
    else:
        out.setdefault("uncertainties", []).append("Citations vérifiées par la règle des chiffres (sans modèle).")
    bad_keys = {key(e): (e["ref"], bad[e["ref"]]) for e in evidence if e["ref"] in bad}
    kept = [c for c in out["citations"] if (c["document_id"], c["page"], c["element_id"]) not in bad_keys]
    for (doc, page, _), (r, why) in bad_keys.items():
        out.setdefault("uncertainties", []).append(f"Citation [{r}] ({doc}, p. {page}) retirée : {why}.")
    for r, why in doubtful.items():
        out.setdefault("uncertainties", []).append(
            f"Citation [{r}] non confirmée par la vérification automatique ({why}) : à vérifier dans le manuel.")
    out["citations"] = kept
    out["evidence_check"] = {"checked": len(out["citations"]) + len(bad_keys), "supported": len(kept),
                             "method": "+".join(method), "mode": "signaler" if signal else "strict",
                             "unconfirmed": len(doubtful)}
    if not kept and out.get("status") == "answered":
        out["status"] = "abstained"
        out.setdefault("uncertainties", []).append("Aucune citation ne soutient la réponse : à vérifier dans le manuel.")
    return out
