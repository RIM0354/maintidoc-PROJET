"""Client web de l'étape 4 : connexion JWT puis toutes les actions par l'API (doublure du workflow)."""
import pytest

from maintidoc.api.identity import hash_password
from maintidoc.ui.web_api import WebApiClient, WebApiError, explain
from tests.api_fixtures import make_client


@pytest.fixture
def web():
    client, directory = make_client()
    for uid in ("u-tech-pompes", "u-lecteur", "u-resp"):
        directory.password_hashes[uid] = hash_password("mdp-" + uid)
    return lambda: WebApiClient(http=client)


def test_sans_connexion_tout_est_refuse(web):
    with pytest.raises(WebApiError) as e:
        web().ask("Comment purger la pompe ?")
    assert e.value.status == 401 and "reconnectez" in explain(e.value)


def test_mauvais_mot_de_passe(web):
    with pytest.raises(WebApiError) as e:
        web().login("u-tech-pompes", "faux")
    assert e.value.status == 401


def test_parcours_complet_technicien(web):
    api = web()
    me = api.login("u-tech-pompes", "mdp-u-tech-pompes")
    assert me["role"] == "technicien" and me["groups"] == ["pompes"]
    assert api.ask("Comment purger la pompe P-101 ?")["status"] in {"answered", "abstained", "needs_clarification"}
    assert isinstance(api.history("P-101"), list)
    with pytest.raises(WebApiError) as e:
        api.history("M-201")                         # hors de son groupe
    assert e.value.status == 403
    d = api.draft("P-101", "Fuite garniture", "Goutte à goutte côté accouplement.")
    with pytest.raises(WebApiError) as e:
        api.approve(d["draft_id"], "0" * 64)         # empreinte d'un autre contenu
    assert e.value.status == 409
    t = api.approve(d["draft_id"], d["content_hash"])
    assert t.get("id") or t.get("ticket_id")
    assert len(api.link_code()["code"]) == 8


def test_lecteur_ne_peut_pas_preparer_de_ticket(web):
    api = web()
    api.login("u-lecteur", "mdp-u-lecteur")
    with pytest.raises(WebApiError) as e:
        api.draft("P-101", "Titre", "Description")
    assert e.value.status == 403


def test_deconnexion(web):
    api = web()
    api.login("u-resp", "mdp-u-resp")
    api.logout()
    with pytest.raises(WebApiError):
        api.me()


def test_la_page_web_ne_contacte_que_l_api():
    src = open("client_web.py", encoding="utf-8").read()
    for direct in ("maintidoc.rag", "maintidoc.agent", "maintidoc.workflow", "mcp_client", "build_agent"):
        assert direct not in src


def test_api_arretee_ou_trop_lente_donne_un_message_clair():
    import httpx
    import pytest

    from maintidoc.ui.web_api import WebApiClient, WebApiError, explain

    for panne, status, mot in ((httpx.ConnectError, 0, "injoignable"), (httpx.ReadTimeout, 504, "Délai")):
        def handler(request, panne=panne):
            raise panne("panne", request=request)

        api = WebApiClient(http=httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(handler)))
        with pytest.raises(WebApiError) as e:
            api.login("u", "p")
        assert e.value.status == status and mot in explain(e.value)
