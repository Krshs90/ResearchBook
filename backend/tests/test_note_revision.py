"""Tests for note revisions, 409 conflict detection, and atomic append (#109)."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.db import connect
from app.routers.notes import _insert, update_note
from app.schemas import NoteUpdate


def test_note_revision_conflict_and_atomic_append(notebook):
    nb_id = notebook["id"]
    conn = connect()
    try:
        nid = _insert(conn, nb_id, kind="manual", title="T", content="Line 1")
        # Stale edit with matching revision succeeds and bumps revision.
        n1 = update_note(nid, NoteUpdate(content="Line 1 edited", expected_revision=1), conn)
        assert n1.revision == 2
        assert n1.content == "Line 1 edited"

        # Another save with stale revision 1 returns 409 and preserves content.
        with pytest.raises(HTTPException) as exc:
            update_note(nid, NoteUpdate(content="Stale overwrite", expected_revision=1), conn)
        assert exc.value.status_code == 409
        assert update_note(nid, NoteUpdate(append="Appended line"), conn).content == "Line 1 edited\n\nAppended line"
        final = update_note(nid, NoteUpdate(title="Renamed"), conn)
        assert final.revision == 4
        assert final.content == "Line 1 edited\n\nAppended line"

        # Older clients omitting expected_revision still work.
        legacy = update_note(nid, NoteUpdate(content="Legacy save"), conn)
        assert legacy.revision == 5
        assert legacy.content == "Legacy save"

        # Passing both content and append is rejected.
        with pytest.raises(HTTPException) as exc2:
            update_note(nid, NoteUpdate(content="a", append="b"), conn)
        assert exc2.value.status_code == 422
    finally:
        conn.close()
