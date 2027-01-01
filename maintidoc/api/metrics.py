"""Observabilité (slide 3 « architecture détaillée » : logs, traces, Prometheus / Grafana).

Indicateurs exposés sur GET /metrics au format Prometheus. Aucun contenu (question, photo, réponse) n'y figure :
seulement des compteurs et des durées, par route et par statut. Un registre par application (les tests en créent
plusieurs). Le lien entre un journal et une requête se fait par l'identifiant X-Request-Id.
"""
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest

LATENCY_BUCKETS = (0.05, 0.1, 0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300)


class Metrics:
    content_type = CONTENT_TYPE_LATEST

    def __init__(self):
        r = self.registry = CollectorRegistry()
        self.requests = Counter("maintidoc_requests_total", "Requêtes HTTP", ["route", "method", "code"], registry=r)
        self.latency = Histogram("maintidoc_request_seconds", "Durée des requêtes", ["route"],
                                 buckets=LATENCY_BUCKETS, registry=r)
        self.answers = Counter("maintidoc_answers_total", "Réponses par statut", ["status"], registry=r)
        self.citations = Counter("maintidoc_citations_total", "Citations vérifiées", ["result"], registry=r)
        self.model_calls = Histogram("maintidoc_model_calls", "Appels modèle par demande",
                                     buckets=(0, 1, 2, 3, 4, 5, 6), registry=r)
        self.tickets = Counter("maintidoc_tickets_created_total", "Tickets créés après approbation", registry=r)
        self.refusals = Counter("maintidoc_refusals_total", "Refus", ["reason"], registry=r)

    def observe_request(self, route: str, method: str, code: int, seconds: float) -> None:
        self.requests.labels(route, method, str(code)).inc()
        self.latency.labels(route).observe(seconds)
        reason = {401: "identite", 403: "droits", 409: "approbation", 422: "controle_entree",
                  429: "quota_ou_budget", 504: "delai"}.get(code)
        if reason:
            self.refusals.labels(reason).inc()

    def observe_answer(self, out: dict) -> None:
        self.answers.labels(str(out.get("status"))).inc()
        ev = out.get("evidence_check")
        if ev:
            self.citations.labels("soutenue").inc(ev.get("supported", 0))
            self.citations.labels("retiree").inc(max(0, ev.get("checked", 0) - ev.get("supported", 0)))
        if out.get("model_calls") is not None:
            self.model_calls.observe(out["model_calls"])

    def render(self) -> bytes:
        return generate_latest(self.registry)
