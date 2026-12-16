# WhatsApp template button/header params (Meta #131008 fix): parse_components, build_vars, provider_send payloads, list_templates
import asyncio, json, os, sys
import pytest
import requests

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv; load_dotenv("/app/backend/.env")
import httpx
import whatsapp_core as W

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
SUP = {"Authorization": f"Bearer {open('/root/wa_superadmin.tok').read().strip()}"}

INVOICE_COMPS = [
    {"type": "HEADER", "format": "TEXT", "text": "Rescigo Health Service Invoice"},
    {"type": "BODY", "text": "Dear {{1}}, invoice {{2}}"},
    {"type": "BUTTONS", "buttons": [{"type": "URL", "text": "Review and pay", "url": "https://rescigo.in/{{1}}"}]},
]


def tpl_of(comps, var_count=2, header_type="none"):
    return {"name": "rescigo_service_invoice", "language": "en", "status": "APPROVED", "header_type": header_type,
            "var_count": var_count, "body": "Dear {{1}}, invoice {{2}}", **W.parse_components(comps)}


@pytest.fixture
def mock_send(monkeypatch):
    sent = {}
    monkeypatch.setattr(W, "creds", lambda: {"key": "k", "phone_id": "p", "waba": "w"})
    real = httpx.AsyncClient

    def h(req):
        sent["p"] = json.loads(req.content)
        sent["url"] = str(req.url)
        return httpx.Response(200, json={"messages": [{"id": "wamid.x"}]})
    monkeypatch.setattr(W.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(h)))
    return sent


def send(tpl, vals, doc=None):
    return asyncio.run(W.provider_send({"mode": "cloud"}, "919000000001", template=tpl, values=vals, doc=doc))


# parse_components
class TestParse:
    def test_url_button_static_header(self):
        p = W.parse_components(INVOICE_COMPS)
        assert p["extras"] == [{"kind": "button", "index": 0, "base": "https://rescigo.in/", "label": "Button 'Review and pay' link"}]
        assert p["unsupported_button"] is None

    def test_header_text_var_and_copy_code(self):
        p = W.parse_components([{"type": "HEADER", "format": "TEXT", "text": "Hi {{1}}"},
                                {"type": "BUTTONS", "buttons": [{"type": "QUICK_REPLY", "text": "ok"},
                                                                {"type": "COPY_CODE", "example": "X"},
                                                                {"type": "URL", "text": "Static", "url": "https://x.in/a"},
                                                                {"type": "URL", "text": "Pay", "url": "https://x.in/p/{{1}}"}]}])
        kinds = [(x["kind"], x.get("index")) for x in p["extras"]]
        assert kinds == [("header", None), ("copy_code", 1), ("button", 3)]
        assert p["extras"][2]["base"] == "https://x.in/p/"

    @pytest.mark.parametrize("bt", ["ORDER_DETAILS", "FLOW"])
    def test_unsupported(self, bt):
        p = W.parse_components([{"type": "BUTTONS", "buttons": [{"type": bt, "text": "Review and pay"}]}])
        assert p["unsupported_button"] == bt and p["extras"] == []

    def test_empty(self):
        assert W.parse_components(None) == {"extras": [], "unsupported_button": None}


# build_vars
class TestBuildVars:
    def test_pads_and_autofills_paylink(self):
        t = tpl_of(INVOICE_COMPS)
        assert W.build_vars(["first_name"], {"first_name": "A", "pay_link": "https://rescigo.in/pay/z"}, t) == ["A", "-", "https://rescigo.in/pay/z"]

    def test_document_link_fallback(self):
        t = tpl_of(INVOICE_COMPS)
        assert W.build_vars(["first_name", "invoice_no"], {"first_name": "A", "invoice_no": "I1", "document_link": "https://d/1"}, t)[2] == "https://d/1"

    def test_mapped_button_kept(self):
        t = tpl_of(INVOICE_COMPS)
        assert W.build_vars(["first_name", "invoice_no", "text:https://rescigo.in/abc"], {"pay_link": "https://other"}, t)[2] == "https://rescigo.in/abc"

    def test_no_tpl_backcompat(self):
        assert W.build_vars(["first_name", "text:x"], {"first_name": "A"}) == ["A", "x"]


# provider_send payloads (mocked httpx)
class TestProviderSend:
    def test_body_and_url_button(self, mock_send):
        t = tpl_of(INVOICE_COMPS)
        assert send(t, ["Manju", "INV1", "https://rescigo.in/pay/abc"]) == "wamid.x"
        comps = mock_send["p"]["template"]["components"]
        assert comps[0] == {"type": "body", "parameters": [{"type": "text", "text": "Manju"}, {"type": "text", "text": "INV1"}]}
        assert comps[1] == {"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": "pay/abc"}]}
        assert mock_send["url"].endswith("/p/messages")

    def test_header_text_param(self, mock_send):
        t = tpl_of([{"type": "HEADER", "format": "TEXT", "text": "Hi {{1}}"}, {"type": "BODY", "text": "x {{1}}"}], var_count=1)
        send(t, ["body1", "Head"])
        comps = mock_send["p"]["template"]["components"]
        assert comps[0] == {"type": "header", "parameters": [{"type": "text", "text": "Head"}]}
        assert comps[1]["type"] == "body"

    def test_unsupported_button_error(self, mock_send):
        t = tpl_of([{"type": "BUTTONS", "buttons": [{"type": "ORDER_DETAILS", "text": "Review and pay"}]}])
        with pytest.raises(W.WaError, match="unsupported 'order details' button"):
            send(t, ["a", "b"])
        assert "p" not in mock_send

    @pytest.mark.parametrize("ht", ["document", "image"])
    def test_media_header_without_file(self, mock_send, ht):
        with pytest.raises(W.WaError, match=f"has a {ht} header"):
            send(tpl_of([], header_type=ht), ["a", "b"])

    def test_document_header_with_file(self, mock_send):
        send(tpl_of([], header_type="document"), ["a", "b"], doc={"url": "https://x/f.pdf", "name": "f.pdf"})
        h = mock_send["p"]["template"]["components"][0]
        assert h == {"type": "header", "parameters": [{"type": "document", "document": {"link": "https://x/f.pdf", "filename": "f.pdf"}}]}

    def test_missing_button_link_error(self, mock_send):
        with pytest.raises(W.WaError, match="needs a link for its button"):
            send(tpl_of(INVOICE_COMPS), ["a", "b", "-"])

    def test_copy_code(self, mock_send):
        t = tpl_of([{"type": "BUTTONS", "buttons": [{"type": "COPY_CODE"}]}], var_count=0)
        send(t, ["SAVE10"])
        assert mock_send["p"]["template"]["components"] == [{"type": "button", "sub_type": "copy_code", "index": "0", "parameters": [{"type": "coupon_code", "coupon_code": "SAVE10"}]}]


# GET /api/crm/whatsapp/templates
class TestListTemplates:
    def test_list_ok(self):
        r = requests.get(f"{BASE_URL}/api/crm/whatsapp/templates", headers=SUP, timeout=90)
        assert r.status_code == 200
        rows = r.json()
        assert isinstance(rows, list)
        assert all("_id" not in t for t in rows)

    def test_ensure_parsed_no_creds_no_crash(self, monkeypatch):
        monkeypatch.setattr(W, "creds", lambda: {"key": "", "phone_id": "", "waba": ""})
        t = {"name": "x", "provider_id": "1"}
        assert asyncio.run(W.ensure_parsed({"mode": "cloud"}, t)) is t
