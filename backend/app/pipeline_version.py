"""Fingerprint of everything that shapes the cacheable early stages. Editing a
prompt, the parser or the model routing changes it, which invalidates the cache."""

import hashlib
from pathlib import Path

_APP = Path(__file__).parent
_SOURCES = (
    "agents/document_intelligence.py",
    "agents/classification.py",
    "agents/knowledge_extraction.py",
    "llm/client.py",
    "llm/prompts/classification.py",
    "llm/prompts/knowledge_extraction.py",
)

PIPELINE_VERSION_KEY = "_pipeline_version"
PIPELINE_VERSION = hashlib.sha256(b"".join((_APP / s).read_bytes() for s in _SOURCES)).hexdigest()[:16]
