"""TraceIQ package."""
import warnings

# Deprecation notices raised inside third-party libraries (not TraceIQ code) are hidden so the
# console stays readable; TraceIQ's own code is kept free of deprecated calls.
for _mod in ("litellm", "chromadb", "pydantic", "httpx", "starlette", "websockets", "onnxruntime", "posthog",
             "opentelemetry", "langchain_core", "langsmith", "sklearn", "reportlab", "pypdf", "google"):
    warnings.filterwarnings("ignore", category=DeprecationWarning, module=_mod)
    warnings.filterwarnings("ignore", category=PendingDeprecationWarning, module=_mod)
