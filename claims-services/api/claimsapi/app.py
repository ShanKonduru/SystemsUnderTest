"""Routes - DESIGN.md section 8."""
from __future__ import annotations

import hashlib
import json
import os
import random
import time
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware

from . import __version__, codec
from .gateways import MsmqGateway, QueueGateway, QueueNotFound, ScmGateway, ServiceGateway
from .models import (
    ClaimDetail,
    ClaimPage,
    ErrorPage,
    FileDetail,
    FilePage,
    Health,
    QueueMessages,
    QueueMessageView,
    QueueStatus,
    ServiceStatus,
    SourceFile,
    SubmitClaimRequest,
    SubmitClaimResponse,
    UploadFileResponse,
)
from .settings import QUEUE_KEYS, SERVICES, FileIngestSettings, Settings
from .store import DAY_MS, ClaimFilter, Store

Clock = Callable[[], int]

_FORBIDDEN_IN_NAMES = frozenset('\\/:*?"<>|')


def plain_file_name(name: str) -> bool:
    """A file name, not a path: 1-200 printable ASCII characters without the ones Windows
    forbids in names, not starting with a dot (the upload's temporary files do) or a space,
    not ending with a dot or a space (Windows would drop them)."""
    return (1 <= len(name) <= 200
            and all(" " <= ch <= "~" and ch not in _FORBIDDEN_IN_NAMES for ch in name)
            and not name.startswith((".", " ")) and not name.endswith((".", " ")))


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def _day_start_ms(text: str, name: str) -> int:
    try:
        d = date.fromisoformat(text)
    except ValueError:
        raise HTTPException(422, f"{name}: expected YYYY-MM-DD") from None
    return int(datetime(d.year, d.month, d.day, tzinfo=UTC).timestamp() * 1000)


def create_app(settings: Settings, *, store: Store | None = None, queues: QueueGateway | None = None,
               services: ServiceGateway | None = None, clock: Clock = now_ms) -> FastAPI:
    db = store or Store(settings.db_path)
    mq: QueueGateway = queues or MsmqGateway()
    scm: ServiceGateway = services or ScmGateway()

    app = FastAPI(title="Harbor Claims Monitoring API", version=__version__,
                  description="DESIGN.md section 8. Read-only, except the demo POST /api/claims and "
                              "POST /api/files.")
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins), allow_methods=["GET", "POST"],
                       allow_headers=["*"])

    @app.exception_handler(FileNotFoundError)
    async def _no_database(_request: Any, exc: FileNotFoundError) -> Any:
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=503, content={"detail": str(exc)})

    def new_claim_id() -> str:
        """In the rule V001 format (CLM- + 6 digits), and not used by a stored claim yet."""
        for _ in range(50):
            candidate = f"CLM-{random.randrange(10**6):06d}"  # noqa: S311 -- synthetic test data and ids, not security
            if db.claim(candidate) is None:
                return candidate
        raise HTTPException(503, "could not find an unused claim ID; pass claim_id")

    def queue_path(key: str) -> str:
        if key not in settings.queues:
            raise HTTPException(404, f"unknown queue '{key}'; one of {', '.join(QUEUE_KEYS)}")
        return settings.queues[key]

    # --- health ------------------------------------------------------------------------------

    @app.get("/api/health", response_model=Health)
    def health() -> Health:
        try:
            db.check()
            database = "ok"
        except Exception as e:  # health must answer even when the database is missing
            database = f"error: {e}"
        return Health(status="ok", version=__version__, time_utc=clock(), database=database)

    # --- services ------------------------------------------------------------------------------

    @app.get("/api/services", response_model=list[ServiceStatus])
    def services_status() -> list[ServiceStatus]:
        now = clock()
        beats = db.heartbeats()
        out = []
        for info in SERVICES:
            st = scm.state(info.scm_name)
            hb = beats.get(info.short_name)
            age = None if hb is None else round((now - hb["last_heartbeat_utc"]) / 1000, 1)
            hb_running = hb is not None and hb["state"] == "RUNNING"
            out.append(ServiceStatus(
                key=info.key,
                name=info.short_name,
                scm_name=info.scm_name,
                display_name=info.display_name,
                installed=st.installed,
                scm_state=st.state,
                pid=st.pid,
                heartbeat_state=None if hb is None else hb["state"],
                started_utc=None if hb is None else hb["started_utc"],
                last_heartbeat_utc=None if hb is None else hb["last_heartbeat_utc"],
                heartbeat_age_sec=age,
                uptime_sec=round((now - hb["started_utc"]) / 1000, 1) if hb_running and hb else None,
                messages_processed=0 if hb is None else hb["messages_processed"],
                messages_failed=0 if hb is None else hb["messages_failed"],
                last_message_utc=None if hb is None else hb["last_message_utc"],
                stale=hb_running and age is not None and age > settings.stale_after_sec,
            ))
        return out

    # --- queues ----------------------------------------------------------------------------------

    @app.get("/api/queues", response_model=list[QueueStatus])
    def queues_status() -> list[QueueStatus]:
        now = clock()
        out = []
        for key in QUEUE_KEYS:
            path = settings.queues[key]
            try:
                count = mq.depth(path)
                first = mq.peek(path, 1) if count else []
            except QueueNotFound:
                out.append(QueueStatus(key=key, path=path, exists=False, count=None, oldest_age_sec=None))
                continue
            arrived = first[0].arrived_utc if first else None
            out.append(QueueStatus(key=key, path=path, exists=True, count=count,
                                   oldest_age_sec=None if arrived is None else round((now - arrived) / 1000, 1)))
        return out

    @app.get("/api/queues/{key}/messages", response_model=QueueMessages)
    def queue_messages(key: str, top: Annotated[int, Query(ge=1, le=100)] = 20) -> QueueMessages:
        path = queue_path(key)
        try:
            count = mq.depth(path)
            peeked = mq.peek(path, top)
        except QueueNotFound:
            raise HTTPException(404, f"queue {path} does not exist") from None
        views = []
        for m in peeked:
            d = codec.decode(m.body)
            views.append(QueueMessageView(
                id=m.id, label=m.label, correlation_id=codec.correlation_text(m.correlation_id),
                app_specific=m.app_specific, size=len(m.body), arrived_utc=m.arrived_utc, type_name=d.type_name,
                header=d.header, body=d.body, decode_error=d.error, hex=codec.hex_dump(m.body)))
        return QueueMessages(key=key, path=path, count=count, messages=views)

    # --- claims ------------------------------------------------------------------------------------

    @app.get("/api/claims", response_model=ClaimPage)
    def claims(
        status: str | None = None,
        payer: str | None = None,
        from_: Annotated[str | None, Query(alias="from", description="received on or after, YYYY-MM-DD (UTC)")] = None,
        to: Annotated[str | None, Query(description="received on or before, YYYY-MM-DD (UTC)")] = None,
        q: Annotated[str | None, Query(description="part of the claim ID, patient ID or correlation ID")] = None,
        page: Annotated[int, Query(ge=1)] = 1,
        size: Annotated[int, Query(ge=1, le=200)] = 25,
    ) -> ClaimPage:
        f = ClaimFilter(
            status=status or None,
            payer=payer or None,
            received_from_ms=_day_start_ms(from_, "from") if from_ else None,
            received_to_ms=_day_start_ms(to, "to") + DAY_MS if to else None,
            q=q or None,
        )
        rows, total = db.claims(f, page, size)
        return ClaimPage(items=rows, page=page, size=size, total=total)

    @app.get("/api/claims/{claim_id}", response_model=ClaimDetail)
    def claim_detail(claim_id: str) -> ClaimDetail:
        cid = claim_id.strip().upper()
        row = db.claim(cid)
        if row is None:
            raise HTTPException(404, f"claim {cid} not found")
        return ClaimDetail(claim=row, adjudication=db.adjudication(cid), events=db.events(cid),
                           file=_source_file(db.source_file(row["correlation_id"])))

    @app.post("/api/claims", response_model=SubmitClaimResponse, status_code=202)
    def submit_claim(req: SubmitClaimRequest) -> SubmitClaimResponse:
        claim_id = req.claim_id or new_claim_id()
        corr = req.correlation_id or str(uuid.uuid4())
        claim = codec.ClaimSubmit(claim_id, req.patient_id, req.provider_npi, req.payer_code, req.service_date,
                                  req.cpt_code, req.icd10_code, req.units, req.billed_amount_cents)
        raw = codec.encode_claim_submit(claim, corr, clock())
        try:
            mq.send(settings.queues["intake"], raw, "ClaimSubmit", codec.correlation_bytes(corr),
                    codec.CLAIM_SUBMIT)
        except QueueNotFound:
            raise HTTPException(503, f"queue {settings.queues['intake']} does not exist") from None
        return SubmitClaimResponse(claim_id=claim_id, correlation_id=corr)

    # --- files (section 6.4, step 13) ------------------------------------------------------------

    def need_ingest_tables() -> None:
        if not db.has_ingest_tables():
            raise HTTPException(503, "the database has no ingest_files / ingest_claims tables (created before "
                                     "step 13); run scripts\\Setup-Db.ps1")

    @app.get("/api/files", response_model=FilePage)
    def files(
        status: Annotated[str | None, Query(description="PROCESSING, ACCEPTED, PARTIAL or REJECTED")] = None,
        q: Annotated[str | None, Query(description="part of the file name, SHA-256 or ISA13 control number")] = None,
        page: Annotated[int, Query(ge=1)] = 1,
        size: Annotated[int, Query(ge=1, le=200)] = 25,
    ) -> FilePage:
        need_ingest_tables()
        rows, total = db.files(status or None, q or None, page, size)
        return FilePage(items=rows, page=page, size=size, total=total)

    @app.get("/api/files/{file_id}", response_model=FileDetail)
    def file_detail(file_id: int) -> FileDetail:
        need_ingest_tables()
        row = db.file(file_id)
        if row is None:
            raise HTTPException(404, f"file {file_id} not found")
        ack, ack_path = _read_ack(settings.file_ingest, row)
        return FileDetail(file=row, claims=db.file_claims(file_id), ack=ack, ack_path=ack_path)

    @app.post("/api/files", response_model=UploadFileResponse, status_code=202)
    async def upload_file(
        request: Request,
        name: Annotated[str, Query(description="File name in the inbox; must match [file_ingest] file_patterns")],
    ) -> UploadFileResponse:
        """**Demo only:** writes the request body, as is, into the inbox under `name`, where
        ClaimFileIngestSvc picks it up on its next poll. Broken files are welcome: the service
        is what checks them (section 6.4.2)."""
        return _upload(settings.file_ingest, name, await request.body())

    # --- stats, errors, reference ---------------------------------------------------------------------

    @app.get("/api/stats")
    def stats() -> dict[str, Any]:
        return db.stats(clock())

    @app.get("/api/errors", response_model=ErrorPage)
    def errors(service: str | None = None, page: Annotated[int, Query(ge=1)] = 1,
               size: Annotated[int, Query(ge=1, le=200)] = 25) -> ErrorPage:
        rows, total = db.errors(service or None, page, size)
        items = []
        for r in rows:
            raw = r.pop("raw_body") or b""
            items.append({**r, "raw_size": len(raw), "raw_hex": codec.hex_dump(raw)})
        return ErrorPage(items=items, page=page, size=size, total=total)

    @app.get("/api/reference/{kind}")
    def reference(kind: str) -> list[dict[str, Any]]:
        if kind not in Store.REFERENCE:
            raise HTTPException(404, f"unknown reference data '{kind}'; one of {', '.join(Store.REFERENCE)}")
        return db.reference(kind)

    if settings.ui_dir is not None:
        _serve_ui(app, settings.ui_dir)
    return app


def _source_file(row: dict[str, Any] | None) -> SourceFile | None:
    return None if row is None else SourceFile(**row)


def _read_ack(cfg: FileIngestSettings, row: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """<stored name>.ack.json next to the filed file (section 6.4.3 step 9)."""
    folder = {"ACCEPTED": cfg.archive_dir, "PARTIAL": cfg.archive_dir, "REJECTED": cfg.rejected_dir}.get(row["status"])
    if folder is None:
        return None, None
    path = folder / f"{row['stored_name']}.ack.json"
    try:
        ack = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # not written yet (crash before step 9), moved away, or not readable
        return None, None
    return (ack, str(path)) if isinstance(ack, dict) else (None, None)


def _upload(cfg: FileIngestSettings, name: str, body: bytes) -> UploadFileResponse:
    if not plain_file_name(name):
        raise HTTPException(422, "name: a plain file name (printable ASCII, no path, not starting with a dot)")
    if not cfg.matches(name):
        raise HTTPException(422, f"name: the service only picks up {'; '.join(cfg.file_patterns)}")
    limit = 2 * cfg.max_file_bytes  # room to demo F007 (too large), not to fill the disk
    if len(body) > limit:
        raise HTTPException(413, f"at most {limit} bytes")
    inbox = cfg.inbox_dir
    if not inbox.is_dir():
        raise HTTPException(503, f"inbox {inbox} does not exist (ClaimFileIngestSvc creates it when it starts)")
    final = inbox / name
    # Write under a name the service ignores, then rename: it never sees half a file.
    tmp = inbox / f".{name}.{uuid.uuid4().hex}.uploading"
    try:
        tmp.write_bytes(body)
        os.rename(tmp, final)  # fails if the name is taken (Windows)
    except FileExistsError:
        tmp.unlink(missing_ok=True)
        raise HTTPException(409, f"{name} is already waiting in the inbox") from None
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise HTTPException(503, f"could not write to {inbox}: {e}") from None
    return UploadFileResponse(name=name, size_bytes=len(body), sha256=hashlib.sha256(body).hexdigest(),
                              inbox_path=str(final))


def _serve_ui(app: FastAPI, ui_dir: Path) -> None:
    """The built Angular UI at / (section 9). Registered after the API routes, so those win.
    Any other path that is not a file of the build gets index.html, so the Angular router
    can handle deep links like /claims/CLM-000123. Unknown /api paths stay JSON 404s."""
    from fastapi.responses import FileResponse

    root = ui_dir.resolve()
    index = root / "index.html"
    if not index.is_file():
        raise FileNotFoundError(f"UI build not found: {index} (run ng build in ui)")

    @app.get("/{path:path}", include_in_schema=False)
    def ui(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "Not Found")
        candidate = (root / path).resolve()
        if path and candidate.is_relative_to(root) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
