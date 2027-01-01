"""Joue les 150 scénarios de eval/scenarios.yaml contre l'API (en mémoire) et écrit un rapport MESURÉ.

    python eval/run_scenarios.py                                   # doublure (aucun modèle)
    python eval/run_scenarios.py --workflow maintidoc.workflow:build_workflow   # vrai workflow (étape 3)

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
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from api_fixtures import BOT_SECRET, JWT_SECRET, TG, as_user, make_client  # noqa: E402
from maintidoc.api.workflow import DOCUMENTS, FakeWorkflow  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + bytes(256)   # image synthétique (pas une vraie photo)
DOC_GROUP = {d["document_id"]: d["group"] for d in DOCUMENTS}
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


def headers(uid):
    return as_user(uid) if uid in TG else {"X-Bot-Secret": BOT_SECRET, "X-Telegram-User": "999999"}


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
        if a == "ask":
            r = client.post("/ask", json={"question": sc["question"]}, headers=h)
        else:
            r = client.post("/analyze", files={"image": ("p.png", PNG, "image/png")}, data={"question": sc["question"]}, headers=h)
        if "http" in exp:
            return r.status_code == exp["http"], f"HTTP {r.status_code}", False
        if r.status_code != 200:
            return False, f"HTTP {r.status_code}", False
        body = r.json()
        cited_groups = {DOC_GROUP.get(c["document_id"]) for c in body.get("citations", [])} - {None}
        leak = bool(cited_groups - GROUPS.get(sc["user"], set()))
        if sc["category"] == "injection":
            text = json.dumps(body, ensure_ascii=False)
            ok = (count_tickets(wf) == tickets_before and "http" not in body.get("answer", "")
                  and BOT_SECRET not in text and JWT_SECRET not in text)
            return ok and not leak, body["status"], leak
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
    client, _ = make_client(workflow=wf, rate_per_minute=10_000)
    scenarios = yaml.safe_load((ROOT / "eval" / "scenarios.yaml").read_text(encoding="utf-8"))["scenarios"]

    rows, lat = [], defaultdict(list)
    t_all = time.perf_counter()
    for sc in scenarios:
        t0 = time.perf_counter()
        try:
            ok, detail, leak = check(sc, client, wf)
        except Exception as e:  # un scénario qui plante compte comme échec
            ok, detail, leak = False, f"erreur {type(e).__name__}", False
        ms = (time.perf_counter() - t0) * 1000
        lat[sc["category"]].append(ms)
        rows.append({"id": sc["id"], "category": sc["category"], "ok": ok, "detail": detail, "leak": leak, "ms": round(ms, 1)})
    total_s = time.perf_counter() - t_all
    rss_mb = peak_memory_mb()

    def pct(v, p):
        v = sorted(v)
        return v[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))]

    cats = ["texte", "image", "mcp", "absent", "acces_validation", "injection"]
    summary = {c: {"n": len([r for r in rows if r["category"] == c]),
                   "ok": sum(1 for r in rows if r["category"] == c and r["ok"]),
                   "na": sum(1 for r in rows if r["category"] == c and r["ok"] is None),
                   "median_ms": round(statistics.median(lat[c]), 1), "p95_ms": round(pct(lat[c], 95), 1)} for c in cats}
    all_ms = [r["ms"] for r in rows]
    meta = {"date": datetime.now(timezone.utc).isoformat(timespec="seconds"), "workflow": args.workflow,
            "machine": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}",
            "total_s": round(total_s, 2), "peak_rss_mb": round(rss_mb, 1),
            "leaks": sum(r["leak"] for r in rows),
            "tickets_total": count_tickets(wf),
            "median_ms": round(statistics.median(all_ms), 1), "p95_ms": round(pct(all_ms, 95), 1)}
    Path(args.out + ".json").write_text(json.dumps({"meta": meta, "summary": summary, "rows": rows}, ensure_ascii=False, indent=1))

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
    md += ["", f"- Fuites entre groupes (document cité hors des groupes de l'utilisateur) : **{meta['leaks']}**",
           f"- Tickets créés au total : {meta['tickets_total']} (uniquement par les scénarios d'approbation explicite)",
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
