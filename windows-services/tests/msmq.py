"""The other side of the services' MSMQ queues: a client of its own, through the Windows MSMQ COM API (pywin32), so the
suite never shares code with the services. Each test's services get a queue prefix of their own (--msmq), and the
test's queues are deleted afterwards."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from typing import Any

try:
    import pythoncom
    import pywintypes
    import win32com.client
except ImportError:  # pragma: no cover - without pywin32 the MSMQ tests are skipped
    win32com = None

# mqoa.idl
RECEIVE_ACCESS, SEND_ACCESS, PEEK_ACCESS, DENY_NONE = 1, 2, 32, 0
NO_TRANSACTION, SINGLE_MESSAGE = 0, 3
QUEUE_EXISTS = -1072824315          # 0xC00E0005


def problem() -> str | None:
    """Why MSMQ can't be used here, or None."""
    if win32com is None:
        return "pywin32 is not installed"
    try:
        pythoncom.CoInitialize()
        win32com.client.Dispatch("MSMQ.MSMQApplication").PrivateQueues  # noqa: B018 - fails without the MSMQ service
    except pywintypes.com_error as e:
        return f"Message Queuing (MSMQ) is not available: {e}"
    return None


@dataclass
class Message:
    id: str
    label: str
    body: str
    correlation_id: str | None

    def json(self) -> Any:
        return json.loads(self.body)


def _format_id(raw: bytes) -> str:
    raw = bytes(raw)
    return f"{uuid.UUID(bytes_le=raw[:16])}\\{int.from_bytes(raw[16:20], 'little')}"


class Queues:
    """The queues .\\private$\\<prefix>.<name> of one test."""

    def __init__(self, prefix: str) -> None:
        self.prefix = prefix

    def path(self, name: str) -> str:
        return f".\\private$\\{self.prefix}.{name}"

    def _open(self, name: str, access: int) -> Any:
        info = win32com.client.Dispatch("MSMQ.MSMQQueueInfo")
        info.PathName = self.path(name)
        return info.Open(access, DENY_NONE)

    def create(self, name: str) -> None:
        """A transactional queue, as the services make them (for messages sent before a service first starts)."""
        info = win32com.client.Dispatch("MSMQ.MSMQQueueInfo")
        info.PathName = self.path(name)
        try:
            info.Create(True, False)
        except pywintypes.com_error as e:
            if e.excepinfo and e.excepinfo[5] == QUEUE_EXISTS or e.hresult == QUEUE_EXISTS:
                return
            raise

    def send(self, name: str, body: Any, label: str = "") -> str:
        """Sends one message (a transaction of its own); a dict or list goes as JSON. Returns MSMQ's message id."""
        queue = self._open(name, SEND_ACCESS)
        try:
            msg = win32com.client.Dispatch("MSMQ.MSMQMessage")
            msg.Label = label
            msg.Body = body if isinstance(body, str) else json.dumps(body)
            msg.Send(queue, SINGLE_MESSAGE)
            return _format_id(msg.Id)
        finally:
            queue.Close()

    def receive_all(self, name: str) -> list[Message]:
        """Takes every message waiting, in order."""
        queue = self._open(name, RECEIVE_ACCESS)
        out: list[Message] = []
        try:
            while (m := queue.Receive(SINGLE_MESSAGE, False, True, 0)) is not None:
                corr = bytes(m.CorrelationId)
                out.append(Message(_format_id(m.Id), m.Label, str(m.Body),
                                   _format_id(corr) if any(corr) else None))
        finally:
            queue.Close()
        return out

    def depth(self, name: str) -> int:
        queue = self._open(name, PEEK_ACCESS)
        try:
            n = 0
            m = queue.PeekCurrent(False, False, 0)
            while m is not None:
                n += 1
                m = queue.PeekNext(False, False, 0)
            return n
        finally:
            queue.Close()

    def collect(self, name: str, count: int, timeout: float = 10.0) -> list[Message]:
        """Takes messages until count have arrived (or the timeout), and returns them all."""
        got: list[Message] = []
        deadline = time.monotonic() + timeout
        while len(got) < count and time.monotonic() < deadline:
            got += self.receive_all(name)
            time.sleep(0.1)
        return got

    def exists(self, name: str) -> bool:
        return any(q.lower().endswith(self.path(name).lower()[1:]) for q in self._all())

    @staticmethod
    def _all() -> list[str]:
        return list(win32com.client.Dispatch("MSMQ.MSMQApplication").PrivateQueues or [])

    def delete_all(self) -> None:
        mine = f"\\private$\\{self.prefix}.".lower()
        for path in self._all():
            if mine in path.lower():
                info = win32com.client.Dispatch("MSMQ.MSMQQueueInfo")
                info.PathName = path
                try:
                    info.Delete()
                except pywintypes.com_error:
                    pass
