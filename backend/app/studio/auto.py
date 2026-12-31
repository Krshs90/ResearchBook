from __future__ import annotations

import asyncio
import json
import logging
import queue
import threading
from collections import Counter

from ..db import connect
from ..i18n import current, use

log = logging.getLogger("researchbook.studio.auto")

_jobs: queue.Queue[tuple[str, str, str]] = queue.Queue()
_pending: Counter[str] = Counter()
_errors: dict[str, str] = {}
_skipped: dict[str, list[str]] = {}
_lock = threading.Lock()
_thread: threading.Thread | None = None


def pending(notebook_id: str) -> int:
    with _lock:
        return _pending[notebook_id]


def last_error(notebook_id: str) -> str | None:
    with _lock:
        return _errors.get(notebook_id)


def skipped_sources(notebook_id: str) -> list[str]:
    with _lock:
        return list(_skipped.get(notebook_id, ()))


def _record_skip(notebook_id: str, source_id: str, message: str) -> None:
    with _lock:
        _errors[notebook_id] = message
        items = _skipped.setdefault(notebook_id, [])
        if source_id not in items:
            items.append(source_id)


def _clear_skip(notebook_id: str, source_id: str) -> None:
    with _lock:
        items = _skipped.get(notebook_id)
        if items and source_id in items:
            items.remove(source_id)
            if not items:
                _skipped.pop(notebook_id, None)


def clear_error(notebook_id: str) -> None:
    with _lock:
        _errors.pop(notebook_id, None)


def retry_skipped(notebook_id: str) -> int:
    """Xếp lịch chạy lại các nguồn đã bị bỏ qua do lỗi / chạm hạn mức chi tiêu."""
    with _lock:
        waiting = _skipped.pop(notebook_id, [])
        if waiting:
            _errors.pop(notebook_id, None)
    return sum(schedule(notebook_id, source_id) for source_id in waiting)


def forget_skipped(notebook_id: str) -> None:
    with _lock:
        _skipped.pop(notebook_id, None)


def _error_of(chunk: str) -> str | None:
    if not chunk.startswith("event: error"):
        return None
    for line in chunk.splitlines():
        if line.startswith("data:"):
            try:
                return str(json.loads(line[5:]).get("message") or "") or None
            except ValueError:
                return None
    return None


def _already_done(conn, notebook_id: str, source_id: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM notes WHERE notebook_id = ? AND kind = 'custom' AND json_extract(meta, '$.auto_source') = ?",
        (notebook_id, source_id),
    ).fetchone() is not None


def schedule(notebook_id: str, source_id: str) -> bool:
    global _thread
    conn = connect()
    try:
        nb = conn.execute("SELECT auto_template_id FROM notebooks WHERE id = ?", (notebook_id,)).fetchone()
        if nb is None or not nb["auto_template_id"] or _already_done(conn, notebook_id, source_id):
            return False
    finally:
        conn.close()
    with _lock:
        _pending[notebook_id] += 1
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_worker, name="auto-template", daemon=True)
            _thread.start()
    _jobs.put((notebook_id, source_id, current()))
    return True


def resume_pending() -> int:
    """Xếp lại lịch cho các nguồn sẵn sàng chưa có ghi chú tự động (vd. sau khi khởi động lại)."""
    conn = connect()
    try:
        rows = conn.execute(
            """SELECT s.notebook_id, s.id FROM sources s
               JOIN notebooks n ON n.id = s.notebook_id
               WHERE n.auto_template_id IS NOT NULL AND n.auto_template_id != ''
                 AND s.status = 'ready'
                 AND NOT EXISTS (
                   SELECT 1 FROM notes nt
                   WHERE nt.notebook_id = s.notebook_id AND nt.kind = 'custom'
                     AND json_extract(nt.meta, '$.auto_source') = s.id
                 )"""
        ).fetchall()
    finally:
        conn.close()
    queued = 0
    for r in rows:
        if schedule(r["notebook_id"], r["id"]):
            queued += 1
    return queued


def _worker() -> None:
    while True:
        notebook_id, source_id, lang = _jobs.get()
        try:
            with use(lang):
                asyncio.run(run_one(notebook_id, source_id))
        except Exception:  # noqa: BLE001
            log.exception("Tự chạy mẫu prompt cho nguồn %s thất bại", source_id)
        finally:
            with _lock:
                _pending[notebook_id] -= 1
                if _pending[notebook_id] <= 0:
                    del _pending[notebook_id]
            _jobs.task_done()


def build_request(conn, registry, notebook_id: str, source_id: str):
    from ..i18n import use as use_lang
    from ..providers.registry import ModelError
    from ..routers.studio import _fit_level, output_lang, studio_model
    from ..services import budget
    from .prompts import auto_reasoning, custom_task
    from .service import StudioRequest
    from .templates import get_template

    nb = conn.execute("SELECT auto_template_id, studio_model FROM notebooks WHERE id = ?", (notebook_id,)).fetchone()
    src = conn.execute("SELECT title FROM sources WHERE id = ? AND notebook_id = ? AND status = 'ready'",
                       (source_id, notebook_id)).fetchone()
    if nb is None or src is None or not nb["auto_template_id"] or _already_done(conn, notebook_id, source_id):
        return None
    template = get_template(conn, nb["auto_template_id"])
    if template is None:
        return None
    try:
        info, provider = studio_model(registry, None, nb["studio_model"])
    except ModelError as exc:
        _record_skip(notebook_id, source_id, exc.message)
        return None
    st = budget.status(conn)
    if st.blocked_for(info.provider):
        _record_skip(notebook_id, source_id, st.message_for(info.provider))
        return None
    lang, setting, _ = output_lang(conn, notebook_id)
    with use_lang(lang):
        task = custom_task(template.display_name(), template.prompt)
    return StudioRequest(
        notebook_id=notebook_id,
        task=task,
        lang=lang,
        lang_auto=setting == "auto",
        model=info,
        provider=provider,
        reasoning_level=_fit_level(info, auto_reasoning(task, None)),
        map_reasoning_level=_fit_level(info, "low"),
        alternatives=registry.picker_models(),
        template_id=template.id,
        source_ids=(source_id,),
        source_title=src["title"],
        extra_meta={"auto_source": source_id},
    )


async def run_one(notebook_id: str, source_id: str, registry=None) -> bool:
    from ..providers.registry import get_registry
    from .service import run_studio

    conn = connect()
    try:
        req = build_request(conn, registry or get_registry(), notebook_id, source_id)
    finally:
        conn.close()
    if req is None:
        return False
    error = None
    async for chunk in run_studio(req):
        error = _error_of(chunk) or error
    if error:
        _record_skip(notebook_id, source_id, error)
    else:
        _clear_skip(notebook_id, source_id)
        with _lock:
            _errors.pop(notebook_id, None)
    return error is None


__all__ = ["build_request", "clear_error", "forget_skipped", "last_error", "pending", "resume_pending",
           "retry_skipped", "run_one", "schedule", "skipped_sources"]
