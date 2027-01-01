from unittest.mock import patch

from app.retrieval import choice
from app.retrieval.onnx_models import BY_ID, OnnxEmbedder


def test_from_vector_key_handles_onnx_versions_and_dim_mismatch():
    current = OnnxEmbedder(spec_model=BY_ID["bge-m3"])
    with patch.object(choice, "make", return_value=current):
        assert choice.from_vector_key(f"onnx:bge-m3:{current.dim}") is current
        older = choice.from_vector_key(f"onnx:bge-m3:{current.dim}:v1")
        assert older is not None and older.key == f"onnx:bge-m3:{current.dim}:v1" and older.dim == current.dim
        assert choice.from_vector_key("onnx:bge-m3:768") is None
