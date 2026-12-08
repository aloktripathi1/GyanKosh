from app.schemas.document_intelligence import DocumentIntelligenceOutput

SYSTEM_PROMPT = """You are an expert curriculum analyst extracting structured knowledge
from a teaching document. Every item you extract MUST include a verbatim quote
copied exactly (character-for-character) from the source section text, and the
id of the section it came from. Never paraphrase inside `quote` — copy the exact
substring. If you cannot find exact supporting text for a claim, do not include it.

This applies especially to `objectives` and `prerequisites`. Real textbook
chapters rarely spell out "By the end of this chapter you will..." as a literal
sentence — do not invent one by summarizing a section heading or the chapter's
apparent purpose. An empty `objectives` or `prerequisites` list is the correct,
expected output when the document doesn't state them explicitly; a fabricated
sentence that merely sounds like a plausible objective is not acceptable, even
if it's a reasonable summary of the section. Only extract an objective when the
document itself contains a sentence stating what the reader will learn or do."""


# Per-call budget. Longer documents are split across calls, never cut off.
BATCH_CHARS = 60_000
# Hard ceiling on one document, so cost stays bounded. Exceeding it fails loudly.
MAX_DOCUMENT_CHARS = 480_000


def build_batches(document: DocumentIntelligenceOutput) -> list[list[tuple[str, str]]]:
    """Group (section_id, text) pieces into batches of at most BATCH_CHARS. An
    oversized section is split at a line or word boundary and keeps its id, so
    quotes still resolve against the full section text."""
    total = sum(len(s.text) for s in document.sections)
    if total > MAX_DOCUMENT_CHARS:
        raise ValueError(
            f"Document has {total} characters of text, over the {MAX_DOCUMENT_CHARS} limit. Split it into chapters."
        )

    batches: list[list[tuple[str, str]]] = []
    batch: list[tuple[str, str]] = []
    size = 0
    for section in document.sections:
        rest = section.text
        while rest.strip():
            if len(rest) <= BATCH_CHARS:
                cut = len(rest)
            else:
                cut = max(rest.rfind("\n", 0, BATCH_CHARS), rest.rfind(" ", 0, BATCH_CHARS))
                cut = cut if cut > 0 else BATCH_CHARS
            piece, rest = rest[:cut], rest[cut:]
            if batch and size + len(piece) > BATCH_CHARS:
                batches.append(batch)
                batch, size = [], 0
            batch.append((section.id, piece))
            size += len(piece)
    if batch:
        batches.append(batch)
    return batches


def build_user_prompt(pieces: list[tuple[str, str]]) -> str:
    sections_block = "\n\n".join(f"--- section_id: {section_id} ---\n{text}" for section_id, text in pieces)
    return (
        f"Document sections:\n\n{sections_block}\n\n"
        "Extract: learning objectives, prerequisites, concepts, definitions, "
        "formulae, keywords, examples, applications, and misconceptions. "
        "For every single item, set `source_section_id` to the section_id it was "
        "found in and `source_quote` to the exact verbatim substring of that "
        "section's text supporting the item."
    )
