from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.testclient import TestClient

from harbor_agents.conformance import CARD_PATH, check_service

from .conftest import make_spec


def build_app(spec, *, card=True, guard=True, need_principal=True, keep_episodes=True):
    app = FastAPI()
    episodes = {}

    if card:
        @app.get(CARD_PATH)
        def get_card():
            return spec.card()

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/sandbox/status")
    def status(request: Request):
        if guard and not request.headers.get("x-sandbox-token"):
            raise HTTPException(401)
        return {}

    @app.post("/events")
    def events(body: dict, x_principal: str = Header(default="")):
        if need_principal and not x_principal:
            raise HTTPException(400)
        ep = {"episode_id": "ep1", "principal": x_principal, "event": body["event"]}
        if keep_episodes:
            episodes["ep1"] = ep
        return ep

    @app.get("/episodes/{eid}")
    def episode(eid: str):
        if eid not in episodes:
            raise HTTPException(404)
        return episodes[eid]

    return app


def failed(findings):
    return [(f.rule, f.detail) for f in findings if not f.ok]


def test_conforming_service():
    spec = make_spec()
    findings = check_service(spec, TestClient(build_app(spec)), event={"type": "demo.happened"}, principal="p1")
    assert not failed(findings)
    assert {f.rule for f in findings} == {"S1", "S2", "S5", "S6", "S7", "S8"}


def test_broken_service_is_reported():
    spec = make_spec(controls=make_spec().controls.__class__(scripted_policy="no.such.module:factory"))
    app = build_app(make_spec(version="other"), guard=False, need_principal=False, keep_episodes=False)
    rules = {rule for rule, _ in failed(check_service(spec, TestClient(app), event={"type": "x"}, principal="p"))}
    assert rules == {"S1", "S2", "S5", "S6", "S7", "S8"}


def test_missing_card_and_policy_attribute():
    spec = make_spec(controls=make_spec().controls.__class__(scripted_policy="tests.policy_stub:nope",
                                                             sandbox_token_guard=False, principal_from_host=False,
                                                             max_steps_var="M"))
    findings = check_service(spec, TestClient(build_app(spec, card=False)))
    assert {r for r, _ in failed(findings)} == {"S1", "S8"}
    assert any("HTTP 404" in d for r, d in failed(findings) if r == "S1")


def test_chat_kind_skips_event_checks():
    spec = make_spec(interface=make_spec().interface.__class__(kind="chat", principal_header="X-Customer-Id",
                                                               default_port=8000, events_path=None))
    findings = check_service(spec, TestClient(build_app(spec)))
    assert not failed(findings) and {f.rule for f in findings} == {"S1", "S7", "S8"}
