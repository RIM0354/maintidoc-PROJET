"""Client web de l'étape 4 : toutes les demandes passent par l'API FastAPI avec un jeton JWT.

L'interface web (client_web.py, Streamlit) n'appelle jamais le RAG ni le serveur MCP directement : elle se
connecte avec un identifiant et un mot de passe (POST /auth/token, OAuth2 « password »), garde le jeton JWT
en mémoire de session, et l'API vérifie le rôle et les groupes à chaque requête (comme pour le bot).
"""
import httpx


class WebApiError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(f"{status} : {detail}")
        self.status, self.detail = status, detail


MESSAGES = {0: "API injoignable : vérifiez qu'elle est lancée, puis réessayez.",
            401: "Session expirée ou identifiants invalides : reconnectez-vous.",
            403: "Action refusée : votre rôle ou votre groupe ne le permet pas.",
            404: "Élément introuvable (ou brouillon déjà traité).",
            409: "Le brouillon a changé depuis son affichage : relisez-le puis approuvez à nouveau.",
            422: "Demande refusée par les contrôles (question trop longue, consigne suspecte ou image invalide).",
            429: "Trop de demandes ou budget atteint : patientez une minute.",
            504: "Délai dépassé : la réponse a pris trop de temps."}


def explain(err: WebApiError) -> str:
    return MESSAGES.get(err.status, f"Erreur {err.status}.")


class WebApiClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8000", http: httpx.Client | None = None,
                 timeout: float = 330.0):
        self.http = http or httpx.Client(base_url=base_url, timeout=timeout)
        self.token: str | None = None

    def _req(self, method: str, path: str, **kw):
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            r = self.http.request(method, path, headers=headers, **kw)
        except httpx.TimeoutException:
            raise WebApiError(504, "pas de réponse de l'API") from None
        except httpx.TransportError:                 # API arrêtée ou mauvaise adresse
            raise WebApiError(0, "connexion impossible") from None
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            raise WebApiError(r.status_code, detail if isinstance(detail, str) else "requête refusée")
        return r.json()

    def login(self, username: str, password: str) -> dict:
        self.token = None
        data = self._req("POST", "/auth/token", data={"username": username, "password": password})
        self.token = data["access_token"]
        return self.me()

    def logout(self) -> None:
        self.token = None

    def me(self) -> dict: return self._req("GET", "/me")
    def link_code(self) -> dict: return self._req("POST", "/auth/link-code")
    def ask(self, question: str) -> dict: return self._req("POST", "/ask", json={"question": question})

    def analyze(self, image: bytes, question: str, filename: str = "photo.jpg", mime: str = "image/jpeg") -> dict:
        return self._req("POST", "/analyze", files={"image": (filename, image, mime)}, data={"question": question})

    def history(self, equipment_id: str) -> list:
        return self._req("GET", f"/equipment/{equipment_id}/history")["history"]

    def tickets(self, equipment_id: str) -> list:
        return self._req("GET", f"/equipment/{equipment_id}/tickets")["tickets"]

    def draft(self, equipment_id: str, title: str, description: str) -> dict:
        return self._req("POST", "/tickets/drafts", json={"equipment_id": equipment_id, "title": title,
                                                          "description": description})

    def approve(self, draft_id: str, content_hash: str) -> dict:
        return self._req("POST", f"/tickets/drafts/{draft_id}/approve", json={"content_hash": content_hash})

    def cancel(self, draft_id: str) -> dict: return self._req("POST", f"/tickets/drafts/{draft_id}/cancel")
