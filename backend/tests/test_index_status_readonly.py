from unittest.mock import patch

from app.retrieval import embedding as emb


def test_index_status_never_starts_background_embedding(client, notebook):
    nb_id = notebook["id"]
    st = {
        "enabled": True, "provider": "openai", "label": "OpenAI", "total": 10, "embedded": 2,
        "phase": "indexing", "downloaded": 0, "download_total": 0, "message": None, "notice": None,
        "embedding": None, "search_label": None,
    }
    with patch.object(emb, "index_status", return_value=st), patch.object(emb, "embed_in_background") as bg:
        for _ in range(5):
            r = client.get(f"/api/notebooks/{nb_id}/index-status")
            assert r.status_code == 200
            assert r.json()["phase"] == "indexing"
        bg.assert_not_called()
