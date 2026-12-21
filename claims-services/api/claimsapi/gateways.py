"""The API's two outside dependencies besides the database: MSMQ and the Service Control
Manager. Routes use the Protocols; production uses the pywin32 classes, unit tests use fakes.

MSMQ COM lessons (also found in step 2): pass Peek/Receive arguments positionally, and read
bodies as bytes(m.Body). Every call runs on a FastAPI worker thread, so COM is initialized
per thread.
"""
from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

MQ_SEND_ACCESS = 2
MQ_PEEK_ACCESS = 32
MQ_DENY_NONE = 0
MQ_SINGLE_MESSAGE = 3
MQ_ERROR_QUEUE_NOT_FOUND = -1072824317  # 0xC00E0003


class QueueNotFound(LookupError):
    pass


@dataclass(frozen=True)
class PeekedMessage:
    id: str
    label: str
    body: bytes
    correlation_id: bytes
    app_specific: int
    arrived_utc: int | None  # epoch ms


@dataclass(frozen=True)
class ServiceState:
    installed: bool
    state: str               # RUNNING / STOPPED / START_PENDING / ... / NOT_INSTALLED
    pid: int | None


class QueueGateway(Protocol):
    def depth(self, path: str) -> int: ...
    def peek(self, path: str, top: int) -> list[PeekedMessage]: ...
    def send(self, path: str, body: bytes, label: str, correlation_id: bytes, app_specific: int) -> None: ...


class ServiceGateway(Protocol):
    def state(self, scm_name: str) -> ServiceState: ...


def to_epoch_ms(value: Any) -> int | None:
    """MSMQ COM dates -> epoch milliseconds.

    MSMQMessage.ArrivedTime / SentTime are LOCAL wall-clock times, but pywin32 hands
    them over tagged as UTC. Rebuild the wall-clock fields as a naive datetime so Python
    applies the machine's time zone (and its DST rule for that date)."""
    if not isinstance(value, datetime):
        return None
    local = datetime(value.year, value.month, value.day, value.hour, value.minute, value.second,
                     value.microsecond)
    return int(local.timestamp() * 1000)


def format_message_id(raw: bytes) -> str:
    """'<guid>\\<n>', the form the MSMQ tools and the services' logs use."""
    raw = bytes(raw)
    if len(raw) != 20:
        return raw.hex()
    return f"{uuid.UUID(bytes_le=raw[:16])}\\{int.from_bytes(raw[16:], 'little')}"


def _hresult(e: Exception) -> int | None:
    args: tuple[Any, ...] = tuple(getattr(e, "args", ()))
    if len(args) >= 3 and isinstance(args[2], tuple) and len(args[2]) >= 6:
        return int(args[2][5])
    return None


class MsmqGateway:
    def __init__(self) -> None:
        self._local = threading.local()

    def _com(self) -> Any:
        import pythoncom
        import win32com.client

        if not getattr(self._local, "ready", False):
            pythoncom.CoInitialize()
            self._local.ready = True
        return win32com.client

    def _open(self, path: str, access: int) -> Any:
        client = self._com()
        info = client.Dispatch("MSMQ.MSMQQueueInfo")
        info.PathName = path
        try:
            return info.Open(access, MQ_DENY_NONE)
        except Exception as e:
            if _hresult(e) == MQ_ERROR_QUEUE_NOT_FOUND:
                raise QueueNotFound(path) from None
            raise

    def depth(self, path: str) -> int:
        client = self._com()
        mgmt = client.Dispatch("MSMQ.MSMQManagement")
        try:
            mgmt.Init(None, path, None)
            return int(mgmt.MessageCount)
        except Exception as e:
            if _hresult(e) == MQ_ERROR_QUEUE_NOT_FOUND:
                raise QueueNotFound(path) from None
            # e.g. a queue no process has opened yet is "not active": count by peeking
            return len(self.peek(path, 1_000_000))

    def peek(self, path: str, top: int) -> list[PeekedMessage]:
        q = self._open(path, MQ_PEEK_ACCESS)
        try:
            out: list[PeekedMessage] = []
            m = q.PeekCurrent(False, True, 0)
            while m is not None and len(out) < top:
                out.append(PeekedMessage(
                    id=format_message_id(bytes(m.Id)),
                    label=str(m.Label or ""),
                    body=bytes(m.Body) if m.Body is not None else b"",
                    correlation_id=bytes(m.CorrelationId),
                    app_specific=int(m.AppSpecific),
                    arrived_utc=to_epoch_ms(m.ArrivedTime),
                ))
                m = q.PeekNext(False, True, 0)
            return out
        finally:
            q.Close()

    def send(self, path: str, body: bytes, label: str, correlation_id: bytes, app_specific: int) -> None:
        client = self._com()
        q = self._open(path, MQ_SEND_ACCESS)
        try:
            m = client.Dispatch("MSMQ.MSMQMessage")
            m.Body = bytes(body)
            m.Label = label
            m.CorrelationId = bytes(correlation_id)
            m.AppSpecific = app_specific
            m.Send(q, MQ_SINGLE_MESSAGE)  # every claims.* queue is transactional (section 3)
        finally:
            q.Close()


_STATES = {1: "STOPPED", 2: "START_PENDING", 3: "STOP_PENDING", 4: "RUNNING",
           5: "CONTINUE_PENDING", 6: "PAUSE_PENDING", 7: "PAUSED"}
ERROR_SERVICE_DOES_NOT_EXIST = 1060


class ScmGateway:
    def state(self, scm_name: str) -> ServiceState:
        import pywintypes
        import win32service

        scm = win32service.OpenSCManager(None, None, win32service.SC_MANAGER_CONNECT)
        try:
            try:
                svc = win32service.OpenService(scm, scm_name, win32service.SERVICE_QUERY_STATUS)
            except pywintypes.error as e:
                if e.winerror == ERROR_SERVICE_DOES_NOT_EXIST:
                    return ServiceState(False, "NOT_INSTALLED", None)
                raise
            try:
                st: Any = win32service.QueryServiceStatusEx(svc)
                pid = int(st["ProcessId"]) or None
                return ServiceState(True, _STATES.get(int(st["CurrentState"]), "UNKNOWN"), pid)
            finally:
                win32service.CloseServiceHandle(svc)
        finally:
            win32service.CloseServiceHandle(scm)
