from importlib import import_module

from memcanvas.backends.memcanvas_backend import (
    AblationPolicy,
    MemCanvasBackend,
    MemCanvasPolicy,
    ModularGraphBackend,
)

__all__ = [
    "AMemBackend",
    "AblationPolicy",
    "DenseRAGBackend",
    "FilesystemBackend",
    "FlatGraphBackend",
    "LongContextBackend",
    "MemCanvasBackend",
    "MemCanvasPolicy",
    "ModularGraphBackend",
    "RAPTORBackend",
]

_BASELINE_MODULES = {
    "AMemBackend": "amem_backend",
    "DenseRAGBackend": "dense_rag_backend",
    "FilesystemBackend": "filesystem_backend",
    "FlatGraphBackend": "flat_graph_backend",
    "LongContextBackend": "long_context_backend",
    "RAPTORBackend": "raptor_backend",
}


def __getattr__(name: str) -> type:
    module = _BASELINE_MODULES.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    backend = getattr(import_module(f".{module}", __name__), name)
    globals()[name] = backend
    return backend
