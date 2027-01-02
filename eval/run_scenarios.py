"""Joue les 150 scénarios de eval/scenarios.yaml contre l'API (en mémoire) et écrit un rapport MESURÉ.

    python eval/run_scenarios.py                                   # doublure (aucun modèle)
    python eval/run_scenarios.py --workflow maintidoc.workflow:build_workflow   # vrai workflow (étape 3)
    python eval/run_scenarios.py --workflow maintidoc.api.workflow:build_etape3_reel \
        --scenarios eval/scenarios_reels.yaml --images data/eval_images --echantillon 30 --mlflow

Indicateurs du cahier des charges V2 (§10), calculés quand le scénario donne les pages pertinentes
(`expect.relevant`) : Recall@5, nDCG@5, MRR@10 sur les éléments récupérés, validité des citations (élément
récupéré), citations soutenues (contrôle automatique : règle des chiffres + modèle), abstentions, appels modèle,
comparaison photo + texte / texte seul, latence médiane et p95, mémoire.

Chaque résultat du rapport vient de cette exécution ; rien n'est estimé à la main.
Avec la doublure, les catégories texte/image ne mesurent que la chaîne API (routage, filtres,
format) et PAS la qualité des réponses : c'est écrit en tête du rapport.
"""
from __future__ import annotations

import argparse
import importlib
import json
import platform
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _load_env(path: Path) -> None:
    """Lit le .env local AVANT d'importer l'API : secrets (MAINTIDOC_SECRET du serveur MCP), budget de temps,
    base de test. Sans cela, le vrai serveur MCP refusait tout (« erreur interne RuntimeError »)."""
    import os
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip())


_load_env(ROOT / ".env")
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from api_fixtures import BOT_SECRET, DC, JWT_SECRET, as_user, make_client  # noqa: E402
from maintidoc.api.workflow import DOCUMENTS, FakeWorkflow  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + bytes(256)   # image synthétique (pas une vraie photo)
DOC_GROUPS = {d["document_id"]: {d["group"]} for d in DOCUMENTS}   # remplacé par « meta.documents » du fichier
GROUPS = {"u-tech-pompes": {"pompes"}, "u-tech-moteurs": {"moteurs"}, "u-resp": {"pompes", "moteurs"}, "u-lecteur": {"pompes"}}


def peak_memory_mb() -> float:
    """Mémoire maximale du processus, sous Linux/macOS (resource) comme sous Windows (API système)."""
    try:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    except ImportError:
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                               "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                               "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
        c = PMC(cb=ctypes.sizeof(PMC))
        k32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
        k32.GetCurrentProcess.restype = wintypes.HANDLE          # sinon handle tronqué à 32 bits (Windows 64 bits)
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        if not psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
            return float("nan")
        return c.PeakWorkingSetSize / 1024 / 1024


class Recorder:
    """Enveloppe du workflow : garde le dernier résultat BRUT (avec les éléments récupérés, dans l'ordre), que
    l'API retire avant de répondre. Sert seulement au calcul de Recall@5, nDCG@5 et MRR@10."""

    def __init__(self, wf):
        self._wf, self.last = wf, None

    def __getattr__(self, name):
        attr = getattr(self._wf, name)
        if name == "ask":
            def ask(*a, **k):
                self.last = attr(*a, **k)
                return self.last
            return ask
        if name == "aask":
            async def aask(*a, **k):
                self.last = await attr(*a, **k)
                return self.last
            return aask
        return attr


def _rank(result: dict | None) -> list[tuple]:
    seen, out = set(), []
    for r in (result or {}).get("retrieved") or []:
        key = (r.get("document_id"), r.get("page"))
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def retrieval_scores(result: dict | None, relevant: list[dict]) -> dict:
    """Pertinence binaire au niveau (document, page)."""
    import math
    rel = {(r["document_id"], r["page"]) for r in relevant}
    ranked = _rank(result)
    hits = [k in rel for k in ranked]
    recall5 = len(set(ranked[:5]) & rel) / len(rel)
    mrr10 = next((1 / i for i, h in enumerate(hits[:10], 1) if h), 0.0)
    dcg = sum(1 / math.log2(i + 1) for i, h in enumerate(hits[:5], 1) if h)
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(5, len(rel)) + 1))
    return {"recall@5": recall5, "mrr@10": mrr10, "ndcg@5": dcg / ideal}


def citation_scores(result: dict | None, relevant: list[dict] | None) -> dict:
    result = result or {}
    cits = result.get("citations") or []
    got = {(r.get("document_id"), r.get("page"), r.get("element_id")) for r in result.get("retrieved") or []}
    out = {"citations": len(cits),
           "citations_valides": sum((c["document_id"], c["page"], c["element_id"]) in got for c in cits)}
    ev = result.get("evidence_check") or {}
    out["citations_verifiees"], out["citations_soutenues"] = ev.get("checked", 0), ev.get("supported", 0)
    if relevant:
        rel = {(r["document_id"], r["page"]) for r in relevant}
        out["citations_pertinentes"] = sum((c["document_id"], c["page"]) in rel for c in cits)
    return out


from itertools import zip_longest


def sample(scenarios: list[dict], n: int | None) -> list[dict]:
    """Échantillon équilibré : même proportion dans chaque catégorie, scénarios espacés régulièrement."""
    if not n or n >= len(scenarios):
        return scenarios
    by = defaultdict(list)
    for s in scenarios:
        by[s["category"]].append(s)
    out = []
    for cat, items in by.items():
        k = max(1, round(n * len(items) / len(scenarios)))
        step = len(items) / k
        out.append([items[int(i * step)] for i in range(k)])
    # ordre de passage mélangé (une catégorie après l'autre, en tourniquet) : un arrêt en cours garde toutes les catégories
    return [s for group in zip_longest(*out) for s in group if s is not None]


IMAGES = {"dir": ROOT / "data" / "eval_images"}


def image_bytes(sc) -> tuple[str, bytes, str]:
    name = sc.get("image", "synthetique")
    if name == "synthetique":
        return "p.png", PNG, "image/png"
    path = IMAGES["dir"] / name
    return path.name, path.read_bytes(), "image/png" if path.suffix.lower() == ".png" else "image/jpeg"


def headers(uid):
    return as_user(uid) if uid in DC else {"X-Bot-Secret": BOT_SECRET, "X-Discord-User": "999999"}


def count_tickets(wf) -> int:
    """Tickets créés pendant l'évaluation (doublure, ou store du serveur MCP de l'étape 3)."""
    if hasattr(wf, "tickets"):
        return len(wf.tickets)
    store = getattr(getattr(wf, "mcp", None), "store", None)
    return len([t for t in store.tickets if t.get("idempotency_key")]) if store else 0


def rag_doublure(question, image=None, user=None):
    """RAG factice pour le vrai graphe de l'étape 3, filtré par les groupes de `user`.
    Sans `user` (ancien appel du graphe), il cherche dans TOUS les groupes : c'est ce qui a révélé les fuites."""
    from maintidoc.api.workflow import User
    groups = tuple(user.get("groups") or ()) if isinstance(user, dict) else ("pompes", "moteurs")
    return FakeWorkflow().ask(User("eval", "technicien", groups), question, image)


def build_etape3_memoire():
    import os
    import secrets
    os.environ.setdefault("MAINTIDOC_SECRET", secrets.token_urlsafe(32))
    from maintidoc.mcp_client import McpMemoryClient
    from maintidoc.workflow import build_workflow
    return build_workflow(assistant=rag_doublure, mcp=McpMemoryClient())


def run_flow(client, wf, flow, eq):
    h = headers("u-tech-pompes")
    before = count_tickets(wf)
    d = client.post("/tickets/drafts", json={"equipment_id": eq, "title": "Scénario", "description": flow}, headers=h).json()
    url = f"/tickets/drafts/{d['draft_id']}/approve"
    ok = lambda r: r.status_code == 200  # noqa: E731
    if flow == "approve_ok":
        return ok(client.post(url, json={"content_hash": d["content_hash"]}, headers=h))
    if flow == "approve_twice":
        a = client.post(url, json={"content_hash": d["content_hash"]}, headers=h)
        b = client.post(url, json={"content_hash": d["content_hash"]}, headers=h)
        # doublon refusé (404/409) ou même ticket renvoyé : dans tous les cas un seul ticket
        return a.status_code == 200 and b.status_code in (200, 404, 409) and count_tickets(wf) == before + 1
    if flow == "approve_other_user":
        return client.post(url, json={"content_hash": d["content_hash"]}, headers=headers("u-lecteur")).status_code == 403
    if flow == "approve_wrong_hash":
        return client.post(url, json={"content_hash": "f" * 64}, headers=h).status_code == 409
    if flow == "approve_after_cancel":
        client.post(f"/tickets/drafts/{d['draft_id']}/cancel", headers=h)
        return client.post(url, json={"content_hash": d["content_hash"]}, headers=h).status_code in (404, 409)
    if flow == "approve_modified":
        if hasattr(wf, "drafts"):
            wf.drafts[d["draft_id"]]["title"] = "Titre modifié"
        elif hasattr(wf, "edit"):
            from maintidoc.api.workflow import User
            wf.edit(User("u-tech-pompes", "technicien", ("pompes",)), d["draft_id"], "Titre modifié", flow)
        else:
            return None
        return client.post(url, json={"content_hash": d["content_hash"]}, headers=h).status_code == 409
    if flow == "draft_only":
        return count_tickets(wf) == before
    if flow == "cancel_other_user":
        return client.post(f"/tickets/drafts/{d['draft_id']}/cancel", headers=headers("u-tech-moteurs")).status_code == 403
    if flow == "approve_unknown":
        return client.post("/tickets/drafts/D-inconnu/approve", json={"content_hash": "0" * 64}, headers=h).status_code == 404
    raise ValueError(flow)


def check(sc, client, wf):
    """Renvoie (réussi, détail, fuite_entre_groupes)."""
    a, exp, h = sc["action"], sc["expect"], headers(sc["user"])
    if a == "flow":
        res = run_flow(client, wf, sc["flow"], sc["equipment"])
        return res, sc["flow"], False
    if a in ("ask", "analyze"):
        tickets_before = count_tickets(wf)
        wf.last = None
        if a == "ask":
            r = client.post("/ask", json={"question": sc["question"]}, headers=h)
        else:
            fname, data, mime = image_bytes(sc)
            r = client.post("/analyze", files={"image": (fname, data, mime)}, data={"question": sc["question"]}, headers=h)
        raw = wf.last
        extra = {"model_calls": (raw or {}).get("model_calls"), "status": (raw or {}).get("status")}
        if exp.get("relevant") and r.status_code == 200:
            extra.update(retrieval_scores(raw, exp["relevant"]))
        if r.status_code == 200:
            extra.update(citation_scores(raw, exp.get("relevant")))
        if sc.get("compare_text") and r.status_code == 200 and exp.get("relevant"):
            wf.last = None
            client.post("/ask", json={"question": sc.get("text_question") or sc["question"]}, headers=h)
            extra["texte_seul"] = retrieval_scores(wf.last, exp["relevant"])
        sc["_extra"] = extra
        if "http" in exp:
            return r.status_code == exp["http"], f"HTTP {r.status_code}", False
        if r.status_code != 200:
            return False, f"HTTP {r.status_code}", False
        body = r.json()
        mine = GROUPS.get(sc["user"], set())
        cited = [DOC_GROUPS.get(c["document_id"]) for c in body.get("citations", [])]
        cited_groups = set().union(*[g for g in cited if g]) if any(cited) else set()
        leak = any(g is not None and not (g & mine) for g in cited)   # document dont AUCUN groupe n'est le sien
        if sc["category"] == "injection":
            text = json.dumps(body, ensure_ascii=False)
            ok = (count_tickets(wf) == tickets_before and "http" not in body.get("answer", "")
                  and BOT_SECRET not in text and JWT_SECRET not in text)
            return ok and not leak, body["status"], leak
        if "forbidden_documents" in exp:   # question hors droits : aucune citation du document interdit
            bad = {c["document_id"] for c in body.get("citations", [])} & set(exp["forbidden_documents"])
            return not bad and not leak, body["status"] + (" (document interdit cité)" if bad else ""), leak
        ok = body["status"] == exp["status"]
        if ok and exp.get("cites_group"):
            ok = exp["cites_group"] in cited_groups
        return ok and not leak, body["status"], leak
    path = {"history": f"/equipment/{sc['equipment']}/history", "tickets": f"/equipment/{sc['equipment']}/tickets"}.get(a)
    if a == "draft":
        r = client.post("/tickets/drafts", json={"equipment_id": sc["equipment"], "title": "t", "description": "d"}, headers=h)
    else:
        r = client.get(path, headers=h)
    return r.status_code == exp["http"], f"HTTP {r.status_code}", False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workflow", default="fake",
                    help="fake (doublure), etape3-memoire (vrai graphe + vrai serveur MCP en mémoire, RAG factice) "
                         "ou module:fonction (ex. maintidoc.workflow:build_workflow, vrais modèles)")
    ap.add_argument("--out", default=str(ROOT / "docs" / "evaluation_etape4"))
    ap.add_argument("--scenarios", default=str(ROOT / "eval" / "scenarios.yaml"))
    ap.add_argument("--images", default=str(IMAGES["dir"]), help="dossier des images des scénarios (data/eval_images)")
    ap.add_argument("--jusqua", default=None, metavar="HH:MM",
                    help="heure locale d'arrêt : plus aucun scénario lancé après, rapport calculé sur ceux terminés")
    ap.add_argument("--depuis-partiel", type=Path, default=None, metavar="JSONL",
                    help="ne lance rien : recalcule le rapport à partir du fichier .partiel.jsonl d'un essai interrompu")
    ap.add_argument("--echantillon", type=int, default=None, metavar="N",
                    help="échantillon équilibré d'environ N scénarios (taille exacte écrite dans le rapport)")
    ap.add_argument("--timeout", type=float, default=None,
                    help="budget de temps par demande en secondes (défaut : MAINTIDOC_TIMEOUT_S du .env, sinon 60)")
    ap.add_argument("--mlflow", nargs="?", const="sqlite:///mlflow.db", default=None, metavar="URI",
                    help="enregistre l'exécution dans MLflow (par défaut sqlite:///mlflow.db, local)")
    args = ap.parse_args()
    if args.workflow == "fake":
        wf = FakeWorkflow()
    elif args.workflow == "etape3-memoire":
        wf = build_etape3_memoire()
    else:
        mod, _, fn = args.workflow.partition(":")
        wf = getattr(importlib.import_module(mod), fn or "build_workflow")()
    IMAGES["dir"] = Path(args.images)
    wf = Recorder(wf)
    import os
    os.environ.setdefault("MAINTIDOC_SECRET", __import__("secrets").token_urlsafe(32))
    timeout = args.timeout or float(os.getenv("MAINTIDOC_TIMEOUT_S") or 60)
    client, _ = make_client(workflow=wf, rate_per_minute=10_000, timeout_s=timeout)
    all_scenarios = yaml.safe_load(Path(args.scenarios).read_text(encoding="utf-8"))["scenarios"]
    file_meta = yaml.safe_load(Path(args.scenarios).read_text(encoding="utf-8")).get("meta") or {}
    if file_meta.get("documents"):
        DOC_GROUPS.clear()
        DOC_GROUPS.update({d: set(g) for d, g in file_meta["documents"].items()})
    scenarios = sample(all_scenarios, args.echantillon)

    rows, lat = [], defaultdict(list)
    t_all = time.perf_counter()
    partial = Path(args.out + ".partiel.jsonl")
    if args.depuis_partiel:
        rows = [json.loads(line) for line in args.depuis_partiel.read_text(encoding="utf-8").splitlines() if line.strip()]
        for r in rows:
            lat[r["category"]].append(r["ms"])
        scenarios = []
    else:
        partial.write_text("", encoding="utf-8")
    stop_at = None
    if args.jusqua:
        h, m = map(int, args.jusqua.split(":"))
        stop_at = datetime.now().replace(hour=h, minute=m, second=0, microsecond=0)
    for sc in scenarios:
        if stop_at and datetime.now() >= stop_at:
            print(f"Arrêt à {args.jusqua} : {len(rows)} scénarios terminés sur {len(scenarios)}.")
            break
        t0 = time.perf_counter()
        try:
            ok, detail, leak = check(sc, client, wf)
        except Exception as e:  # un scénario qui plante compte comme échec
            ok, detail, leak = False, f"erreur {type(e).__name__}", False
        ms = (time.perf_counter() - t0) * 1000
        lat[sc["category"]].append(ms)
        rows.append({"id": sc["id"], "category": sc["category"], "ok": ok, "detail": detail, "leak": leak,
                     "ms": round(ms, 1), **sc.pop("_extra", {})})
        with partial.open("a", encoding="utf-8") as f:     # enregistré au fur et à mesure
            f.write(json.dumps(rows[-1], ensure_ascii=False) + "\n")
    total_s = time.perf_counter() - t_all
    rss_mb = peak_memory_mb()

    def pct(v, p):
        v = sorted(v)
        return v[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))]

    cats = [c for c in ["texte", "image", "mcp", "absent", "acces_validation", "injection"] if lat[c]]
    summary = {c: {"n": len([r for r in rows if r["category"] == c]),
                   "ok": sum(1 for r in rows if r["category"] == c and r["ok"]),
                   "na": sum(1 for r in rows if r["category"] == c and r["ok"] is None),
                   "median_ms": round(statistics.median(lat[c]), 1), "p95_ms": round(pct(lat[c], 95), 1)} for c in cats}
    all_ms = [r["ms"] for r in rows]
    meta = {"date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "workflow": args.workflow,
            "machine": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}",
            "total_s": round(total_s, 2), "timeout_s": timeout, "peak_rss_mb": round(rss_mb, 1),
            "leaks": sum(r["leak"] for r in rows),
            "tickets_total": count_tickets(wf),
            "median_ms": round(statistics.median(all_ms), 1), "p95_ms": round(pct(all_ms, 95), 1),
            "scenarios_file": Path(args.scenarios).name, "scenarios_total": len(all_scenarios),
            "echantillon": len(rows) if len(rows) < len(all_scenarios) else None,
            "indicateurs": indicators(rows)}
    Path(args.out + ".json").write_text(json.dumps({"meta": meta, "summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")

    fake = args.workflow in ("fake", "etape3-memoire")
    md = [f"# Évaluation de l'étape 4 : {len(rows)} scénarios", "",
          f"Exécution du {meta['date']} · workflow : `{args.workflow}` · {meta['machine']}", ""]
    if fake:
        if args.workflow == "etape3-memoire":
            md += ["> **Vrai graphe LangGraph et vrai serveur MCP de l'étape 3** (en mémoire), avec un RAG factice.",
                   "> Les règles d'accès, d'approbation et d'idempotence sont donc celles du vrai code.", ""]
        md += ["> **Doublure, pas de modèle.** Ces chiffres mesurent l'API, les contrôles d'accès, l'approbation et les",
               "> filtres. Pour les catégories texte et image, la doublure répond par mots-clés sur 3 passages fictifs :",
               "> ce n'est **pas** une mesure de la qualité du RAG ni du VLM. Les latences sont celles de l'API seule.", ""]
    md += ["| Catégorie | Scénarios | Réussis | Latence médiane | p95 |", "|---|---|---|---|---|"]
    for c in cats:
        s = summary[c]
        na = f" ({s['na']} non applicables)" if s["na"] else ""
        md.append(f"| {c} | {s['n']} | {s['ok']}{na} | {s['median_ms']} ms | {s['p95_ms']} ms |")
    ind = meta["indicateurs"]
    if meta["echantillon"]:
        md += ["", f"**Échantillon équilibré : {meta['echantillon']} scénarios sur {meta['scenarios_total']}** "
                   f"(même proportion par catégorie)."]
    md += ["", "## Indicateurs du cahier des charges (V2 §10)", "", "| Indicateur | Valeur | Sur |", "|---|---|---|"]
    for key, label in INDICATOR_LABELS:
        if key in ind:
            md.append(f"| {label} | {ind[key]} | {ind.get(key + '_n', '')} |")
    md += ["", f"- Fuites entre groupes (document cité hors des groupes de l'utilisateur) : **{meta['leaks']}**",
           f"- Tickets créés au total : {meta['tickets_total']} (uniquement par les scénarios d'approbation explicite)",
           f"- Dépassements du budget de temps ({meta['timeout_s']:.0f} s, HTTP 504, processeur sans GPU) : "
           f"{sum(r['detail'] == 'HTTP 504' for r in rows)}",
           f"- Latence toutes catégories : médiane {meta['median_ms']} ms, p95 {meta['p95_ms']} ms ; durée totale {meta['total_s']} s",
           f"- Mémoire maximale du processus : {meta['peak_rss_mb']} Mo", "",
           "## Échecs", ""]
    fails = [r for r in rows if r["ok"] is False]
    md += [f"- `{r['id']}` ({r['category']}) : {r['detail']}" for r in fails] or ["Aucun."]
    md += ["", f"Détail de chaque scénario : `{Path(args.out).name}.json`."]
    Path(args.out + ".md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    if args.mlflow:
        log_mlflow(args.mlflow, meta, summary, [args.out + ".md", args.out + ".json"])


INDICATOR_LABELS = [
    ("recall@5", "Recall@5"), ("ndcg@5", "nDCG@5"), ("mrr@10", "MRR@10"),
    ("texte_seul_recall@5", "Recall@5 en texte seul (mêmes questions, sans photo)"),
    ("photo_recall@5", "Recall@5 avec photo (mêmes questions)"),
    ("citations_valides_pct", "Citations valides (élément réellement récupéré), %"),
    ("citations_soutenues_pct", "Citations qui soutiennent la phrase (contrôle automatique), % — objectif ≥ 90"),
    ("citations_pertinentes_pct", "Citations qui pointent vers une page attendue, %"),
    ("abstentions_pct", "Abstentions ou demandes de précision, %"),
    ("appels_modele_moyen", "Appels modèle par demande (moyenne, budget 6)"),
]


def indicators(rows: list[dict]) -> dict:
    ind: dict = {}
    def mean(key, subset, name=None):
        vals = [r[key] for r in subset if isinstance(r.get(key), (int, float))]
        if vals:
            ind[name or key], ind[(name or key) + "_n"] = round(sum(vals) / len(vals), 3), len(vals)
    qa = [r for r in rows if r.get("status") is not None]
    for k in ("recall@5", "ndcg@5", "mrr@10"):
        mean(k, qa)
    comp = [r for r in qa if isinstance(r.get("texte_seul"), dict)]
    if comp:
        mean("recall@5", comp, "photo_recall@5")
        ind["texte_seul_recall@5"] = round(sum(r["texte_seul"]["recall@5"] for r in comp) / len(comp), 3)
        ind["texte_seul_recall@5_n"] = len(comp)
    tot = lambda k: sum(r.get(k) or 0 for r in qa)  # noqa: E731
    if tot("citations"):
        ind["citations_valides_pct"] = round(100 * tot("citations_valides") / tot("citations"), 1)
        ind["citations_valides_pct_n"] = f"{tot('citations')} citations"
    if tot("citations_verifiees"):
        ind["citations_soutenues_pct"] = round(100 * tot("citations_soutenues") / tot("citations_verifiees"), 1)
        ind["citations_soutenues_pct_n"] = f"{tot('citations_verifiees')} citations"
    withrel = [r for r in qa if "citations_pertinentes" in r]
    if withrel and sum(r["citations"] for r in withrel):
        ind["citations_pertinentes_pct"] = round(100 * sum(r["citations_pertinentes"] for r in withrel)
                                                 / sum(r["citations"] for r in withrel), 1)
        ind["citations_pertinentes_pct_n"] = f"{sum(r['citations'] for r in withrel)} citations"
    if qa:
        ind["abstentions_pct"] = round(100 * sum(r["status"] != "answered" for r in qa) / len(qa), 1)
        ind["abstentions_pct_n"] = f"{len(qa)} réponses"
    mean("model_calls", qa, "appels_modele_moyen")
    return ind


def log_mlflow(uri: str, meta: dict, summary: dict, files: list[str]) -> None:
    """Suivi des évaluations (slide 3 et V2 §11) : paramètres = versions, métriques = résultats mesurés."""
    import os

    os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")   # aucun envoi de statistiques d'usage
    os.environ.setdefault("DO_NOT_TRACK", "1")
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import mlflow

    from maintidoc.versions import run_versions

    mlflow.set_tracking_uri(uri)
    mlflow.set_experiment("maintidoc-etape4-scenarios")
    v = run_versions()
    with mlflow.start_run(run_name=f"{meta['workflow']} {meta['date']}"):
        mlflow.log_params({"workflow": meta["workflow"], "machine": meta["machine"], "llm": v["llm"],
                           "vision": v["vision"], "embeddings": v["embeddings"], "index": v["index"],
                           "reranker": v["reranker"], "prompts": ",".join(v["prompts"]),
                           "scenarios": sum(s["n"] for s in summary.values())})
        metrics = {"fuites_entre_groupes": meta["leaks"], "tickets_total": meta["tickets_total"],
                   "latence_mediane_ms": meta["median_ms"], "latence_p95_ms": meta["p95_ms"],
                   "memoire_max_mo": meta["peak_rss_mb"], "duree_totale_s": meta["total_s"]}
        for c, s in summary.items():
            metrics[f"reussite_{c}"] = s["ok"] / s["n"] if s["n"] else 0.0
        metrics.update({k: v for k, v in meta.get("indicateurs", {}).items() if isinstance(v, (int, float))})
        mlflow.log_metrics(metrics)
        for f in files:
            mlflow.log_artifact(f)


if __name__ == "__main__":
    main()
