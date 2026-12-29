from __future__ import annotations

import asyncio
import contextvars
import os
import threading
import time
import uuid
from collections import OrderedDict, defaultdict, deque
from collections.abc import Callable
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from starlette.requests import Request
from starlette.types import ASGIApp, Receive, Scope, Send

from app.anon import client_ip
from app.config import (
    DATA_DIR,
    MAX_ORAL_JSON_REQUEST_BYTES,
    MAX_UPLOAD_BYTES,
    UPLOAD_DIR,
    UPLOAD_QUOTA_BYTES,
    UPLOAD_RATE_LIMIT,
    UPLOAD_RATE_WINDOW_SEC,
)

MULTIPART_OVERHEAD_BYTES = 256 * 1024
MAX_UPLOAD_REQUEST_BYTES = MAX_UPLOAD_BYTES + MULTIPART_OVERHEAD_BYTES
MAX_DEMO_REQUEST_BYTES = 16 * 1024
DEFAULT_MAX_CONCURRENT_UPLOADS = 2
GUARDED_JOB_CREATE_PATHS = {"/api/jobs", "/api/jobs/demo"}
ORAL_GENERATE_PATH = "/api/oral/generate"
DEFAULT_UPLOAD_READ_TIMEOUT_SEC = 60.0
UPLOAD_RETRY_AFTER_SEC = "2"
REPLAY_CHUNK_BYTES = 64 * 1024

_hits: OrderedDict[str, deque[float]] = OrderedDict()
_ndltd_hits: OrderedDict[str, deque[float]] = OrderedDict()
_ndltd_ip_active: dict[str, int] = defaultdict(int)
_lock = threading.RLock()
_active_uploads = 0
_ndltd_global_active = 0
_reserved_quota_bytes = 0
NDLTD_RATE_LIMIT = 30
NDLTD_RATE_WINDOW_SEC = 60
NDLTD_IP_CONCURRENCY = 4
NDLTD_GLOBAL_CONCURRENCY = 4
DEFAULT_MAX_TRACKED_IPS = 10000
_upload_quota_commit: contextvars.ContextVar[Callable[[], None] | None] = contextvars.ContextVar(
    "upload_quota_commit",
    default=None,
)


def upload_tmp_dir() -> Path:
    path = DATA_DIR / "tmp"
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:
        pass
    return path


def clear_upload_tmp() -> None:
    path = upload_tmp_dir()
    for item in path.iterdir():
        for attempt in range(8):
            try:
                if item.is_file() or item.is_symlink():
                    item.unlink()
                break
            except FileNotFoundError:
                break
            except PermissionError:
                if attempt == 7:
                    break
                time.sleep(0.05)


def max_concurrent_uploads() -> int:
    return max(int(os.environ.get("THESIS_UPLOAD_MAX_CONCURRENT", str(DEFAULT_MAX_CONCURRENT_UPLOADS))), 1)


def upload_read_timeout_sec() -> float:
    return max(float(os.environ.get("THESIS_UPLOAD_READ_TIMEOUT_SEC", str(DEFAULT_UPLOAD_READ_TIMEOUT_SEC))), 0.05)


def max_tracked_ips() -> int:
    raw = (os.environ.get("THESIS_MAX_TRACKED_IPS") or str(DEFAULT_MAX_TRACKED_IPS)).strip()
    try:
        value = int(raw)
    except ValueError:
        value = DEFAULT_MAX_TRACKED_IPS
    return max(value, 1)


def reset_limits() -> None:
    global _active_uploads, _ndltd_global_active, _reserved_quota_bytes
    with _lock:
        _hits.clear()
        _ndltd_hits.clear()
        _ndltd_ip_active.clear()
        _active_uploads = 0
        _ndltd_global_active = 0
        _reserved_quota_bytes = 0


def _prune_rate_queue(queue: deque[float], now: float, window: float) -> None:
    while queue and now - queue[0] > window:
        queue.popleft()


def _evict_rate_keys(store: OrderedDict[str, deque[float]], now: float, window: float) -> None:
    cap = max_tracked_ips()
    if len(store) < cap:
        return
    expired = [ip for ip, queue in store.items() if not queue or now - queue[-1] > window]
    for ip in expired:
        if len(store) < cap:
            break
        store.pop(ip, None)
    while len(store) >= cap and store:
        store.popitem(last=False)


def _rate_queue(store: OrderedDict[str, deque[float]], ip: str, now: float, window: float) -> deque[float]:
    queue = store.get(ip)
    if queue is None:
        _evict_rate_keys(store, now, window)
        queue = deque()
        store[ip] = queue
    else:
        store.move_to_end(ip)
        _prune_rate_queue(queue, now, window)
    return queue


def _try_begin_upload() -> bool:
    global _active_uploads
    with _lock:
        if _active_uploads >= max_concurrent_uploads():
            return False
        _active_uploads += 1
        return True


def _end_upload() -> None:
    global _active_uploads
    with _lock:
        _active_uploads = max(_active_uploads - 1, 0)


def check_upload_rate(ip: str) -> None:
    limit = int(os.environ.get("THESIS_UPLOAD_RATE_LIMIT", str(UPLOAD_RATE_LIMIT)))
    window = float(os.environ.get("THESIS_UPLOAD_RATE_WINDOW_SEC", str(UPLOAD_RATE_WINDOW_SEC)))
    now = time.time()
    with _lock:
        q = _rate_queue(_hits, ip, now, window)
        if len(q) >= limit:
            raise HTTPException(status_code=429, detail="上傳次數過多，請稍後再試")
        q.append(now)


def check_ndltd_rate(ip: str) -> None:
    limit = int(os.environ.get("THESIS_NDLTD_RATE_LIMIT", str(NDLTD_RATE_LIMIT)))
    window = float(os.environ.get("THESIS_NDLTD_RATE_WINDOW_SEC", str(NDLTD_RATE_WINDOW_SEC)))
    now = time.time()
    with _lock:
        q = _rate_queue(_ndltd_hits, ip, now, window)
        if len(q) >= limit:
            raise HTTPException(status_code=429, detail="查詢次數過多，請稍後再試")
        q.append(now)


def begin_ndltd_query(ip: str) -> None:
    global _ndltd_global_active
    ip_limit = max(int(os.environ.get("THESIS_NDLTD_IP_CONCURRENCY", str(NDLTD_IP_CONCURRENCY))), 1)
    global_limit = max(int(os.environ.get("THESIS_NDLTD_GLOBAL_CONCURRENCY", str(NDLTD_GLOBAL_CONCURRENCY))), 1)
    with _lock:
        if _ndltd_global_active >= global_limit or _ndltd_ip_active[ip] >= ip_limit:
            raise HTTPException(status_code=503, detail="目前查詢人數較多，請稍後再試")
        _ndltd_global_active += 1
        _ndltd_ip_active[ip] += 1


def end_ndltd_query(ip: str) -> None:
    global _ndltd_global_active
    with _lock:
        _ndltd_global_active = max(_ndltd_global_active - 1, 0)
        current = _ndltd_ip_active.get(ip, 0) - 1
        if current <= 0:
            _ndltd_ip_active.pop(ip, None)
        else:
            _ndltd_ip_active[ip] = current


def uploads_usage_bytes() -> int:
    total = 0
    if not UPLOAD_DIR.exists():
        return 0
    for path in UPLOAD_DIR.rglob("*"):
        if path.is_file():
            try:
                total += path.stat().st_size
            except FileNotFoundError:
                continue
    return total


def quota_limit_bytes() -> int:
    return int(os.environ.get("THESIS_UPLOAD_QUOTA_BYTES", str(UPLOAD_QUOTA_BYTES)))


def _quota_exceeded() -> HTTPException:
    return HTTPException(status_code=507, detail="目前儲存空間已滿，請稍後再試或刪除不需要的檔案")


def check_disk_quota(incoming_bytes: int = 0) -> None:
    quota = quota_limit_bytes()
    incoming = max(int(incoming_bytes), 0)
    with _lock:
        usage = uploads_usage_bytes()
        reserved = _reserved_quota_bytes
        if usage + reserved + incoming > quota:
            raise _quota_exceeded()


def reserve_disk_quota(size_bytes: int) -> int:
    global _reserved_quota_bytes
    size = max(int(size_bytes), 0)
    quota = quota_limit_bytes()
    with _lock:
        usage = uploads_usage_bytes()
        if usage + _reserved_quota_bytes + size > quota:
            raise _quota_exceeded()
        _reserved_quota_bytes += size
        return size


def adjust_disk_quota_reservation(delta_bytes: int) -> None:
    global _reserved_quota_bytes
    delta = int(delta_bytes)
    if delta == 0:
        return
    if delta > 0:
        reserve_disk_quota(delta)
        return
    with _lock:
        _reserved_quota_bytes = max(_reserved_quota_bytes + delta, 0)


def _release_disk_quota_locked(size_bytes: int) -> None:
    global _reserved_quota_bytes
    size = max(int(size_bytes), 0)
    if size <= 0:
        return
    _reserved_quota_bytes = max(_reserved_quota_bytes - size, 0)


def release_disk_quota(size_bytes: int) -> None:
    size = max(int(size_bytes), 0)
    if size <= 0:
        return
    with _lock:
        _release_disk_quota_locked(size)


class QuotaReservation:
    def __init__(self) -> None:
        self.size = 0
        self._released = False

    def ensure(self, size_bytes: int) -> None:
        if self._released:
            return
        target = max(int(size_bytes), 0)
        if target <= self.size:
            return
        extra = target - self.size
        reserve_disk_quota(extra)
        self.size = target

    def shrink_to(self, size_bytes: int) -> None:
        if self._released:
            return
        target = max(int(size_bytes), 0)
        if target >= self.size:
            return
        release_disk_quota(self.size - target)
        self.size = target

    def _release_locked(self) -> None:
        if self._released:
            return
        self._released = True
        if self.size:
            _release_disk_quota_locked(self.size)
        self.size = 0

    def release(self) -> None:
        with _lock:
            self._release_locked()


def commit_upload_bytes(
    path: Path,
    data: bytes,
    reservation: QuotaReservation | None = None,
) -> None:
    """Write committed upload bytes and drop the matching quota reservation atomically."""
    with _lock:
        path.write_bytes(data)
        if reservation is not None:
            reservation._release_locked()
            return
        callback = _upload_quota_commit.get()
        if callable(callback):
            callback()


def attach_disk_quota_reservation(request: Request, size_bytes: int) -> QuotaReservation:
    reservation = getattr(request.state, "disk_quota_reservation", None)
    if not isinstance(reservation, QuotaReservation) or reservation._released:
        reservation = QuotaReservation()
        request.state.disk_quota_reservation = reservation
        request.state.disk_quota_owned = True
    reservation.ensure(size_bytes)
    request.state.quota_reserved_bytes = reservation.size
    return reservation


def release_request_disk_quota(request: Request) -> None:
    if not getattr(request.state, "disk_quota_owned", False):
        return
    reservation = getattr(request.state, "disk_quota_reservation", None)
    if isinstance(reservation, QuotaReservation):
        reservation.release()
    request.state.disk_quota_owned = False
    request.state.quota_reserved_bytes = 0


def release_committed_disk_quota(request: Request) -> None:
    reservation = getattr(request.state, "disk_quota_reservation", None)
    if isinstance(reservation, QuotaReservation):
        reservation.release()
    request.state.disk_quota_owned = False
    request.state.quota_reserved_bytes = 0


def bind_upload_quota_commit(callback: Callable[[], None]):
    return _upload_quota_commit.set(callback)


def reset_upload_quota_commit(token) -> None:
    _upload_quota_commit.reset(token)


def notify_upload_committed() -> None:
    callback = _upload_quota_commit.get()
    if callable(callback):
        callback()


def remaining_disk_quota_bytes(already_reserved: int = 0) -> int:
    quota = quota_limit_bytes()
    with _lock:
        usage = uploads_usage_bytes()
        reserved = _reserved_quota_bytes
    return max(quota - usage - reserved + max(int(already_reserved), 0), 0)


def _upfront_chunked_reservation_bytes(request_limit: int) -> int:
    remaining = remaining_disk_quota_bytes()
    return min(max(int(request_limit), 0), remaining)


class _PayloadTooLarge(Exception):
    pass


class _QuotaExceeded(Exception):
    pass


class _UploadTimeout(Exception):
    pass


class _ClientDisconnected(Exception):
    pass


async def _send_http_exception(
    exc: HTTPException,
    scope: Scope,
    receive: Receive,
    send: Send,
    headers: dict[str, str] | None = None,
) -> None:
    response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=headers)
    await response(scope, receive, send)


def _safe_unlink(path: Path | None) -> None:
    if path is None:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


async def _stream_body_to_tmp(
    receive: Receive,
    limit: int,
    quota_remaining: int,
    timeout_sec: float,
    reservation: QuotaReservation | None = None,
) -> Path:
    tmp_path = upload_tmp_dir() / f"{uuid.uuid4().hex}.part"
    total = 0
    deadline = time.monotonic() + timeout_sec
    try:
        with tmp_path.open("wb") as handle:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise _UploadTimeout()
                try:
                    message = await asyncio.wait_for(receive(), timeout=remaining)
                except asyncio.TimeoutError as exc:
                    raise _UploadTimeout() from exc
                if message["type"] == "http.disconnect":
                    raise _ClientDisconnected()
                if message["type"] != "http.request":
                    continue
                body = message.get("body") or b""
                total += len(body)
                if total > limit:
                    raise _PayloadTooLarge()
                if reservation is not None:
                    if total > reservation.size:
                        raise _QuotaExceeded()
                elif total > quota_remaining:
                    raise _QuotaExceeded()
                if body:
                    handle.write(body)
                if not message.get("more_body"):
                    handle.flush()
                    return tmp_path
    except Exception:
        _safe_unlink(tmp_path)
        raise


def _replay_receive_file(path: Path, receive: Receive) -> Receive:
    handle = path.open("rb")
    finished = False

    async def replay() -> dict:
        nonlocal finished
        if finished:
            return await receive()
        chunk = handle.read(REPLAY_CHUNK_BYTES)
        if not chunk:
            finished = True
            handle.close()
            return {"type": "http.request", "body": b"", "more_body": False}
        nxt = handle.read(1)
        if nxt:
            handle.seek(-1, os.SEEK_CUR)
            return {"type": "http.request", "body": chunk, "more_body": True}
        finished = True
        handle.close()
        return {"type": "http.request", "body": chunk, "more_body": False}

    return replay  # type: ignore[return-value]


class UploadGuardMiddleware:
    """Reject oversized or over-quota uploads before Starlette parses multipart."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path")
        if scope["type"] != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return
        if path == ORAL_GENERATE_PATH:
            await self._guard_oral(scope, receive, send)
            return
        if path not in GUARDED_JOB_CREATE_PATHS:
            await self.app(scope, receive, send)
            return

        is_demo = path == "/api/jobs/demo"
        request_limit = MAX_DEMO_REQUEST_BYTES if is_demo else MAX_UPLOAD_REQUEST_BYTES
        too_large_detail = "請求內容過大" if is_demo else "檔案超過 25MB 上限"

        request = Request(scope, receive)
        try:
            check_upload_rate(client_ip(request))
        except HTTPException as exc:
            await _send_http_exception(exc, scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        raw_length = headers.get("content-length")
        declared = None
        if raw_length is not None and raw_length.strip() != "":
            try:
                declared = int(raw_length)
            except ValueError:
                await _send_http_exception(
                    HTTPException(status_code=400, detail="無效的 Content-Length"),
                    scope,
                    receive,
                    send,
                )
                return
            if declared < 0:
                await _send_http_exception(
                    HTTPException(status_code=400, detail="無效的 Content-Length"),
                    scope,
                    receive,
                    send,
                )
                return

        reservation = QuotaReservation()
        try:
            if declared is not None:
                reservation.ensure(declared)
            else:
                upfront = _upfront_chunked_reservation_bytes(request_limit)
                if upfront <= 0:
                    raise _quota_exceeded()
                reservation.ensure(upfront)
        except HTTPException as exc:
            reservation.release()
            await _send_http_exception(exc, scope, receive, send)
            return

        if declared is not None and declared > request_limit:
            reservation.release()
            await _send_http_exception(
                HTTPException(status_code=413, detail=too_large_detail),
                scope,
                receive,
                send,
                headers={"Connection": "close"},
            )
            return

        if not _try_begin_upload():
            reservation.release()
            await _send_http_exception(
                HTTPException(status_code=503, detail="目前上傳人數較多，請稍後再試"),
                scope,
                receive,
                send,
                headers={"Retry-After": UPLOAD_RETRY_AFTER_SEC},
            )
            return

        tmp_path: Path | None = None
        try:
            quota_remaining = remaining_disk_quota_bytes(reservation.size)
            try:
                tmp_path = await _stream_body_to_tmp(
                    receive,
                    request_limit,
                    quota_remaining,
                    upload_read_timeout_sec(),
                    reservation=reservation,
                )
            except _PayloadTooLarge:
                await _send_http_exception(
                    HTTPException(status_code=413, detail=too_large_detail),
                    scope,
                    receive,
                    send,
                    headers={"Connection": "close"},
                )
                return
            except _QuotaExceeded:
                await _send_http_exception(
                    HTTPException(status_code=507, detail="目前儲存空間已滿，請稍後再試或刪除不需要的檔案"),
                    scope,
                    receive,
                    send,
                )
                return
            except _UploadTimeout:
                await _send_http_exception(
                    HTTPException(status_code=408, detail="上傳逾時，請重試"),
                    scope,
                    receive,
                    send,
                )
                return
            except _ClientDisconnected:
                return
            size = tmp_path.stat().st_size if tmp_path.exists() else 0
            try:
                if size > reservation.size:
                    reservation.ensure(size)
                else:
                    reservation.shrink_to(size)
            except HTTPException as exc:
                await _send_http_exception(exc, scope, receive, send)
                return
            state = scope.setdefault("state", {})
            state["disk_quota_reservation"] = reservation
            state["quota_reserved_bytes"] = reservation.size
            state["disk_quota_owned"] = False
            await self.app(scope, _replay_receive_file(tmp_path, receive), send)
        finally:
            reservation.release()
            _safe_unlink(tmp_path)
            _end_upload()

    async def _guard_oral(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        content_type = (headers.get("content-type") or "").lower()
        is_json = "application/json" in content_type
        request_limit = MAX_ORAL_JSON_REQUEST_BYTES if is_json else MAX_UPLOAD_REQUEST_BYTES
        too_large_detail = "文字超過 20 萬字上限" if is_json else "檔案超過 25MB 上限"

        request = Request(scope, receive)
        try:
            check_upload_rate(client_ip(request))
        except HTTPException as exc:
            await _send_http_exception(exc, scope, receive, send)
            return

        raw_length = headers.get("content-length")
        declared = None
        if raw_length is not None and raw_length.strip() != "":
            try:
                declared = int(raw_length)
            except ValueError:
                await _send_http_exception(
                    HTTPException(status_code=400, detail="無效的 Content-Length"),
                    scope,
                    receive,
                    send,
                )
                return
            if declared < 0:
                await _send_http_exception(
                    HTTPException(status_code=400, detail="無效的 Content-Length"),
                    scope,
                    receive,
                    send,
                )
                return

        reservation = QuotaReservation()
        try:
            if declared is not None:
                reservation.ensure(declared)
            else:
                upfront = _upfront_chunked_reservation_bytes(request_limit)
                if upfront <= 0:
                    raise _quota_exceeded()
                reservation.ensure(upfront)
        except HTTPException as exc:
            reservation.release()
            await _send_http_exception(exc, scope, receive, send)
            return

        if declared is not None and declared > request_limit:
            reservation.release()
            await _send_http_exception(
                HTTPException(status_code=413, detail=too_large_detail),
                scope,
                receive,
                send,
                headers={"Connection": "close"},
            )
            return

        if not _try_begin_upload():
            reservation.release()
            await _send_http_exception(
                HTTPException(status_code=503, detail="目前上傳人數較多，請稍後再試"),
                scope,
                receive,
                send,
                headers={"Retry-After": UPLOAD_RETRY_AFTER_SEC},
            )
            return

        tmp_path: Path | None = None
        try:
            quota_remaining = remaining_disk_quota_bytes(reservation.size)
            try:
                tmp_path = await _stream_body_to_tmp(
                    receive,
                    request_limit,
                    quota_remaining,
                    upload_read_timeout_sec(),
                    reservation=reservation,
                )
            except _PayloadTooLarge:
                await _send_http_exception(
                    HTTPException(status_code=413, detail=too_large_detail),
                    scope,
                    receive,
                    send,
                    headers={"Connection": "close"},
                )
                return
            except _QuotaExceeded:
                await _send_http_exception(
                    HTTPException(status_code=507, detail="目前儲存空間已滿，請稍後再試或刪除不需要的檔案"),
                    scope,
                    receive,
                    send,
                )
                return
            except _UploadTimeout:
                await _send_http_exception(
                    HTTPException(status_code=408, detail="上傳逾時，請重試"),
                    scope,
                    receive,
                    send,
                )
                return
            except _ClientDisconnected:
                return
            size = tmp_path.stat().st_size if tmp_path.exists() else 0
            try:
                if size > reservation.size:
                    reservation.ensure(size)
                else:
                    reservation.shrink_to(size)
            except HTTPException as exc:
                await _send_http_exception(exc, scope, receive, send)
                return
            await self.app(scope, _replay_receive_file(tmp_path, receive), send)
        finally:
            reservation.release()
            _safe_unlink(tmp_path)
            _end_upload()
