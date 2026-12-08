"""Regression tests for defects found in code review. Each failed before its fix."""

import io

import pytest
from fastapi import HTTPException
from docx import Document as DocxDocument
from pptx import Presentation
from pptx.util import Inches

from app.agents import document_intelligence, knowledge_extraction
from app.agents.grounding import UnresolvedGroundingRefError, resolve_grounding_refs
from app.api import documents, rate_limit
from app.llm.prompts import knowledge_extraction as ke_prompt
from app.pipeline_version import PIPELINE_VERSION, PIPELINE_VERSION_KEY
from app.schemas.activity_generator import ActivityGenerationOutput
from app.schemas.assessment_generator import (
    MCQ,
    AssessmentGenerationOutput,
    NumericalQuestion,
    PeriodAssessment,
)
from app.schemas.common import SourceSpan
from app.schemas.content_generator import PeriodContentOutput
from app.schemas.document_intelligence import DocumentIntelligenceOutput, DocumentSection
from app.schemas.gap_analysis import GapAnalysisOutput
from app.schemas.knowledge_extraction import GroundedItem, KnowledgeExtractionOutput
from app.tasks import pipeline_tasks
from app.validation import answer_check, grounding_check


def _extraction(*items):
    empty = {name: [] for name in KnowledgeExtractionOutput.model_fields}
    return KnowledgeExtractionOutput(**{**empty, "keywords": list(items)})


def _item(text, quote=None, start=0):
    quote = quote or text
    return GroundedItem(text=text, source_span=SourceSpan(section_id="s1", start_char=start, end_char=start + len(quote), quote=quote))


def test_sentence_containing_a_keyword_does_not_resolve():
    with pytest.raises(UnresolvedGroundingRefError):
        resolve_grounding_refs(_extraction(_item("current")), ["Electric current is destroyed inside a resistor"])


def test_changed_number_does_not_resolve():
    item = _item("The potential difference across the resistor in this circuit is 12 volts")
    with pytest.raises(UnresolvedGroundingRefError):
        resolve_grounding_refs(_extraction(item), ["The potential difference across the resistor in this circuit is 21 volts"])


def test_empty_citation_list_is_rejected():
    with pytest.raises(UnresolvedGroundingRefError):
        resolve_grounding_refs(_extraction(_item("current")), [])


def test_validation_flags_quote_that_is_not_in_the_source():
    document = DocumentIntelligenceOutput(
        document_id="d", sections=[DocumentSection(id="s1", level=1, text="Water boils at 100 C.")], raw_text="x"
    )
    result = grounding_check.check(
        _extraction(_item("Water boils at 50 C.")),
        PeriodContentOutput(periods=[]),
        ActivityGenerationOutput(periods=[]),
        AssessmentGenerationOutput(periods=[]),
        GapAnalysisOutput(gaps=[]),
        document,
    )
    assert not result.passed


def _assessment(mcqs=(), numerical=()):
    return AssessmentGenerationOutput(
        periods=[PeriodAssessment(period_number=1, mcqs=list(mcqs), short_answer=[], long_answer=[], numerical=list(numerical))]
    )


def _numerical(answer, expression):
    return NumericalQuestion(question="q", correct_answer=answer, solution_steps=[], source_spans=[], answer_expression=expression)


def test_wrong_numerical_key_is_flagged_and_right_one_passes():
    assert answer_check.check(_assessment(numerical=[_numerical(5, "220 / 44")])).passed
    assert not answer_check.check(_assessment(numerical=[_numerical(4, "220 / 44")])).passed
    assert not answer_check.check(_assessment(numerical=[_numerical(5, None)])).passed


@pytest.mark.parametrize("expression", ["__import__('os').system('id')", "9**9**9", "a + 1", "(1).real", "1/0"])
def test_hostile_or_broken_expressions_never_run(expression):
    assert not answer_check.check(_assessment(numerical=[_numerical(1, expression)])).passed


def test_mcq_key_out_of_range_and_duplicate_options_are_flagged():
    bad = MCQ(question="q", options=["A", "a "], correct_option_index=4, explanation="e", source_spans=[])
    assert len(answer_check.check(_assessment(mcqs=[bad])).issues) == 2


def _prompts(document):
    return " ".join(ke_prompt.build_user_prompt(b) for b in ke_prompt.build_batches(document))


def _parse(file_type, content):
    return document_intelligence.run(document_intelligence.DocumentIntelligenceInput("d", file_type, content))


def test_long_text_is_batched_not_truncated():
    document = _parse("txt", ("word " * 30_000 + "TAILMARKER").encode())
    assert len(ke_prompt.build_batches(document)) > 1
    assert "TAILMARKER" in _prompts(document)


def test_over_ceiling_document_fails_loudly():
    with pytest.raises(ValueError, match="limit"):
        ke_prompt.build_batches(_parse("txt", b"a" * (ke_prompt.MAX_DOCUMENT_CHARS + 1)))


def test_docx_and_pptx_tables_reach_the_prompt():
    docx = DocxDocument()
    docx.add_paragraph("intro")
    docx.add_table(rows=1, cols=1).rows[0].cells[0].text = "DOCXCELL"
    buffer = io.BytesIO()
    docx.save(buffer)
    assert "DOCXCELL" in _prompts(_parse("docx", buffer.getvalue()))

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    table = slide.shapes.add_table(1, 1, Inches(1), Inches(1), Inches(2), Inches(1)).table
    table.cell(0, 0).text = "PPTXCELL"
    buffer = io.BytesIO()
    deck.save(buffer)
    assert "PPTXCELL" in _prompts(_parse("pptx", buffer.getvalue()))


def test_batched_extraction_drops_repeats():
    draft_cls = knowledge_extraction._KnowledgeExtractionDraft
    empty = {name: [] for name in draft_cls.model_fields}
    item = {"text": "Same  item", "source_section_id": "s1", "source_quote": "q"}
    draft = draft_cls(**{**empty, "keywords": [item]})
    assert len(knowledge_extraction._merge([draft, draft]).keywords) == 1


class _Prior:
    def __init__(self, stage_results):
        self.stage_results = stage_results


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def query(self, *a):
        return self

    join = filter = order_by = limit = lambda self, *a: self

    def all(self):
        return self.rows


def test_cache_ignores_results_from_an_older_pipeline_version():
    stale = _Prior({"classification": {"v": "old"}, PIPELINE_VERSION_KEY: "old"})
    fresh = _Prior({"classification": {"v": "new"}, PIPELINE_VERSION_KEY: PIPELINE_VERSION})
    args = ("hash", "pdf", None, None)
    assert documents._find_cached_stage_results(_Query([stale]), *args) == {}
    assert documents._find_cached_stage_results(_Query([stale, fresh]), *args) == {"classification": {"v": "new"}}


class _Request:
    def __init__(self, ip):
        self.headers = {"x-forwarded-for": ip}
        self.client = None


def test_rate_limit_per_client_and_global(monkeypatch):
    class Limits:
        max_llm_requests_per_hour_per_client = 2
        max_llm_requests_per_day = 3

    monkeypatch.setattr(rate_limit, "get_settings", lambda: Limits())
    rate_limit.reset()
    rate_limit.limit_llm_requests(_Request("1.1.1.1"))
    rate_limit.limit_llm_requests(_Request("1.1.1.1"))
    with pytest.raises(HTTPException):
        rate_limit.limit_llm_requests(_Request("1.1.1.1"))
    rate_limit.limit_llm_requests(_Request("2.2.2.2"))
    with pytest.raises(HTTPException):
        rate_limit.limit_llm_requests(_Request("3.3.3.3"))
    rate_limit.reset()


def test_recovery_continues_past_a_failing_job(monkeypatch):
    seen = []

    def run(job_id):
        seen.append(job_id)
        if job_id == "a":
            raise RuntimeError("boom")

    monkeypatch.setattr(pipeline_tasks, "_unfinished_job_ids", lambda: ["a", "b"])
    monkeypatch.setattr(pipeline_tasks, "run_job_in_background", run)
    pipeline_tasks.recover_unfinished_jobs()
    assert seen == ["a", "b"]
