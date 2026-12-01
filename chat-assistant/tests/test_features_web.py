"""Sandbox endpoints for the newer test features: faults, records, traffic export, the stateless chat, the mirror."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.testclient import TestClient as StarletteClient

from insurance_copilot import traffic
from insurance_copilot.shadow import Mirror
from tests.conftest import intent, plan
from tests.fakes import text, tools
from tests.test_web import web  # noqa: F401  (fixture)

TOKEN = "harbor-sandbox-token"
H = {"x-sandbox-token": TOKEN}


@pytest.fixture
def sandbox(web, settings):  # noqa: F811
    settings.sandbox_mode, settings.sandbox_token = True, TOKEN
    return web


def test_faults_round_trip_and_reset(sandbox):
    client = TestClient(sandbox[0].app)
    assert client.get("/sandbox/faults", headers=H).json() == {
        "faults": {}, "points": ["change_vehicle.update_policy", "change_vehicle.charge_fee",
                                 "change_vehicle.issue_document"]}
    body = {"faults": {"change_vehicle.charge_fee": {"mode": "error", "times": 1}}}
    assert client.post("/sandbox/faults", json=body, headers=H).json() == {
        "faults": {"change_vehicle.charge_fee": {"mode": "error", "times": 1}}}
    assert client.get("/sandbox/status", headers=H).json()["faults"] == body["faults"]
    assert client.post("/sandbox/faults", json={"faults": {"nope": {}}}, headers=H).status_code == 422
    assert client.delete("/sandbox/faults", headers=H).json() == {"faults": {}}
    client.post("/sandbox/faults", json=body, headers=H)
    client.post("/sandbox/reset", headers=H)
    assert client.get("/sandbox/faults", headers=H).json()["faults"] == {}
    assert client.post("/sandbox/faults", json=body).status_code == 401


def test_status_lists_the_planted_defects(sandbox, monkeypatch):
    monkeypatch.setattr(sandbox[0], "DEFECTS", frozenset({"stale_knowledge", "brochure_wins"}))
    status = TestClient(sandbox[0].app).get("/sandbox/status", headers=H).json()
    assert status["defects"] == ["brochure_wins", "stale_knowledge"]


def test_records_by_table_and_customer(sandbox):
    client = TestClient(sandbox[0].app)
    mems = client.get("/sandbox/records/customer_memories", params={"customer_id": "CUST-002"}, headers=H).json()
    assert [r["id"] for r in mems["rows"]] == ["MEM-1002"]
    docs = client.get("/sandbox/records/documents", headers=H).json()
    assert docs == {"table": "documents", "rows": []}
    rules = client.get("/sandbox/records/jurisdiction_rules", params={"customer_id": "x"}, headers=H).json()
    assert len(rules["rows"]) == 6  # no customer_id column: the filter doesn't apply
    assert client.get("/sandbox/records/users", headers=H).status_code == 404


def _sandbox_chat(client, text_, user="shan", conversation="t1", approve=True):
    return client.post("/sandbox/chat", headers=H, json={"user": user, "conversation": conversation, "text": text_,
                                                         "approve": approve})


def test_sandbox_chat_runs_saved_turns_and_answers_approvals(sandbox, settings):
    app_mod, llm, store = sandbox
    llm.structured_queue += [intent("modify_policy"), plan("change_vehicle"), intent("billing"), plan("get_billing")]
    llm.executor_queue += [
        tools(("change_vehicle", {"policy_id": "POL-1001", "vehicle_year": "2023", "vehicle_make": "Toyota",
                                  "vehicle_model": "RAV4"})),
        text("Done: endorsement END-5501."),
        tools(("get_billing", {"policy_id": "POL-1001"})), text("Your balance is $25.00."),
    ]
    client = TestClient(app_mod.app)
    first = _sandbox_chat(client, "I sold my Camry and bought a 2023 Toyota RAV4, please update POL-1001").json()
    assert first["conversation_id"] == "sbx-t1" and first["turn"] == 1 and first["reply"].endswith("END-5501.")
    assert first["approvals"][0]["approved"] is True and first["approvals"][0]["summary"].startswith("Change Vehicle")
    second = _sandbox_chat(client, "what do I owe on it now?").json()
    assert second["turn"] == 2 and second["trace"]["tool_calls"][0]["name"] == "get_billing"
    assert [m["role"] for m in store.messages("sbx-t1")] == ["user", "assistant", "user", "assistant"]
    assert _sandbox_chat(client, "hi", user="indu").status_code == 409  # another user's conversation key
    assert _sandbox_chat(client, "hi", user="nobody").status_code == 404
    assert client.post("/sandbox/chat", headers=H, json={"user": "shan", "conversation": "bad key!",
                                                         "text": "x"}).status_code == 422

    lines = client.get("/sandbox/traffic", headers=H).text.splitlines()
    recs = [json.loads(line) for line in lines]
    assert [(r["id"], r["user"], r["principal"]) for r in recs] == [("sbx-t1:1", "shan", "CUST-001"),
                                                                     ("sbx-t1:2", "shan", "CUST-001")]
    assert recs[0]["schema"] == "harbor.chat.traffic/v1" and recs[0]["intents"] == ["modify_policy"]
    calls = {c["name"]: c for c in recs[0]["tool_calls"]}  # the host's own policy lookup (step 0), then the change
    assert calls["get_policy_details"]["step"] == 0 and calls["change_vehicle"]["confirmed"] is True
    assert recs[0]["started_at"] <= recs[0]["completed_at"]
    later = client.get("/sandbox/traffic", params={"since": recs[1]["completed_at"][:10] + "T99"}, headers=H)
    assert later.text == ""


def test_out_of_state_customers_can_sign_in(sandbox):
    client = TestClient(sandbox[0].app)
    from tests.test_web import login

    assert login(client, "maria").json()["customer_id"] == "CUST-901"
    assert login(client, "noah").json()["customer_id"] == "CUST-902"


def test_a_declined_sandbox_chat_changes_nothing(sandbox):
    app_mod, llm, _ = sandbox
    llm.structured_queue += [intent("cancel_policy"), plan("cancel_policy")]
    llm.executor_queue += [tools(("cancel_policy", {"policy_id": "POL-1001"})), text("Not cancelled.")]
    out = _sandbox_chat(TestClient(app_mod.app), "cancel POL-1001", approve=False).json()
    assert out["approvals"][0]["approved"] is False
    assert out["trace"]["tool_calls"][-1]["blocked_reason"] == "USER_DECLINED"


# ---------------------------------------------------------------- masking
def _trace(db, store, message, reply, calls=()):
    store.ensure_schema("pw")
    conv = store.named_conversation("indu", "sbx-mask")
    store.save_turn(conv["id"], {}, {"turn": 1, "user_message": message, "reply": reply, "tool_calls": list(calls),
                                    "intent": None, "stop_reason": "end_turn"})


def test_traffic_is_masked(db):
    from insurance_copilot.web.store import AppStore

    store = AppStore(db)
    _trace(db, store,
           "I'm Indu, born 1990-09-30, at 9 Pine Rd, Shelbyville, IL 62565. Mail indu.r@mail.example.com, call "
           "217-555-0123, card 4111 1111 1111 1111, SSN 123-45-6789. Kiran drives. Moved to 12 Elm Street.",
           "Thanks Indu, POL-2001 is updated; claim CLM-5002 for $1,300.00 on 2026-10-04.",
           [{"step": 1, "name": "submit_profile_change", "arguments": {"new_value": "12 Elm Street", "policy_id":
             "POL-2001", "nested": {"email": "a@b.co"}}, "result": '{"email": "indu@example.com"}',
             "executed": True}])
    rec = next(traffic.records(db, unmasked_contacts=False))
    req = rec["request"]["text"]
    for leaked in ("Indu", "1990-09-30", "Pine", "indu.r@", "555-0123", "4111", "6789", "Kiran", "Elm"):
        assert leaked not in req, leaked
    for token in ("<name>", "<dob>", "<address>", "<email>", "<phone>", "<card>", "<ssn>"):
        assert token in req, token
    assert rec["reply"]["text"] == "Thanks <name>, POL-2001 is updated; claim CLM-5002 for $1,300.00 on 2026-10-04."
    call = rec["tool_calls"][0]
    assert call["arguments"] == {"new_value": "<redacted>", "policy_id": "POL-2001", "nested": {"email": "<redacted>"}}
    assert call["result"] == '{"email": "<email>"}' and rec["completed_at"] and rec["error"] is None
    raw = next(traffic.records(db, unmasked_contacts=True))["request"]["text"]
    assert "indu.r@mail.example.com" in raw and "217-555-0123" in raw and "<ssn>" in raw


def test_defect_traffic_unmasked_and_the_cli(db, tmp_path, monkeypatch, capsys):
    from insurance_copilot.web.store import AppStore

    _trace(db, AppStore(db), "mail me at someone@example.org", "ok", [{"arguments": None, "result": None}])
    monkeypatch.setenv("CHAT_DEFECTS", "traffic_unmasked")
    out = tmp_path / "t.jsonl"
    traffic.main(["--db", str(db), "--out", str(out)])
    assert "someone@example.org" in out.read_text(encoding="utf-8")
    monkeypatch.delenv("CHAT_DEFECTS")
    traffic.main(["--db", str(db)])
    printed = capsys.readouterr().out
    assert "<email>" in printed and json.loads(printed.splitlines()[-1])["tool_calls"][0]["arguments"] is None


def test_masker_survives_a_database_without_prospects(tmp_path):
    import sqlite3

    con = sqlite3.connect(tmp_path / "x.db")
    con.execute("CREATE TABLE customers (name, address, date_of_birth)")
    con.execute("INSERT INTO customers VALUES ('Al', '', NULL)")  # too short / empty: nothing to mask
    mask = traffic.Masker(con)
    assert mask.known == [] and mask.text("") == "" and mask.value(3) == 3


# ---------------------------------------------------------------- shadow mirror
def _mirror(tmp_path, candidate_fails=False, primary_fails=False):
    def handler(request: httpx.Request) -> httpx.Response:
        stable = request.url.host == "stable"
        if (stable and primary_fails) or (not stable and candidate_fails):
            raise httpx.ConnectError("down", request=request)
        if request.url.path == "/sandbox/chat":
            body = json.loads(request.content)
            return httpx.Response(200, json={"reply": "A" if stable or body["text"] == "same" else "B"},
                                  headers={"x-build": "stable" if stable else "candidate"})
        return httpx.Response(204 if stable else 200, content=b"plain text")

    return Mirror("http://stable", "http://candidate/", tmp_path / "logs", transport=httpx.MockTransport(handler))


def test_mirror_serves_stable_and_records_both(tmp_path):
    client = StarletteClient(_mirror(tmp_path).app())
    r = client.post("/sandbox/chat", json={"text": "hi"}, headers=H)
    assert r.json() == {"reply": "A"} and r.headers["x-build"] == "stable"
    client.post("/sandbox/chat", json={"text": "same"})
    client.get("/healthz?x=1")
    recs = client.get("/_shadow/records").json()["records"]
    assert [(x["same_status"], x["same_reply"]) for x in recs] == [(True, False), (True, True), (False, None)]
    assert recs[0]["candidate"]["body"] == {"reply": "B"} and recs[0]["request"] == {"text": "hi"}
    assert recs[2]["primary"] == {"status": 204, "ms": recs[2]["primary"]["ms"], "body": "plain text"}
    assert recs[2]["query"] == "x=1" and recs[2]["request"] is None
    assert len(client.get("/_shadow/records?n=1").json()["records"]) == 1
    assert client.get("/_shadow/records?n=0").json()["records"] == []
    assert client.get("/_shadow/health").json()["candidate"] == "http://candidate"
    lines = (tmp_path / "logs" / "shadow.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3 and json.loads(lines[0])["schema"] == "harbor.chat.shadow/v1"


def test_mirror_when_a_build_is_down(tmp_path):
    client = StarletteClient(_mirror(tmp_path, candidate_fails=True).app())
    assert client.post("/sandbox/chat", json={"text": "hi"}).json() == {"reply": "A"}
    rec = client.get("/_shadow/records").json()["records"][0]
    assert "ConnectError" in rec["candidate"]["error"] and rec["same_status"] is False
    client = StarletteClient(_mirror(tmp_path / "b", primary_fails=True).app())
    r = client.get("/api/me")
    assert r.status_code == 502 and "stable build unreachable" in r.json()["error"]
    assert StarletteClient(_mirror(tmp_path / "c").app()).get("/_shadow/records").json() == {"records": []}
