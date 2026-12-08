from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.job import Job
from app.models.tkp_version import TKPVersion
from app.orchestrator import stage_runners
from app.publishing.pdf_renderer import render_assessment_book, render_lesson_plans, render_teacher_guide
from app.schemas.activity_generator import ActivityGenerationOutput
from app.schemas.assessment_generator import AssessmentGenerationOutput
from app.schemas.classification import ClassificationOutput
from app.schemas.content_generator import PeriodContentOutput
from app.schemas.document_intelligence import DocumentIntelligenceOutput
from app.schemas.gap_analysis import GapAnalysisOutput
from app.schemas.knowledge_extraction import KnowledgeExtractionOutput
from app.schemas.teaching_planner import TeachingPlanOutput
from app.schemas.tkp import TeacherKnowledgePackage
from app.storage import get_storage
from app.schemas.validation import ValidationReport
from app.validation import answer_check, consistency_check, grounding_check, schema_check

REGENERATABLE_SECTIONS = (
    "classification",
    "extracted_knowledge",
    "teaching_plan",
    "period_content",
    "activities",
    "assessments",
    "learning_gaps",
)


class RegenerationError(Exception):
    pass


def _doc_intel(job: Job) -> DocumentIntelligenceOutput:
    if "document_intelligence" not in job.stage_results:
        raise RegenerationError("Original document_intelligence checkpoint is missing for this job")
    return DocumentIntelligenceOutput.model_validate(job.stage_results["document_intelligence"])


def _regenerate_field(section: str, tkp_version: TKPVersion, job: Job) -> dict:
    """Run only the one agent needed for `section`, using the TKP version's
    current fields (not the original job.stage_results) as context — so a
    prior regeneration of an upstream section is reflected. Delegates the
    actual agent-invocation logic to stage_runners, the same functions the
    sequential pipeline uses for the equivalent stage."""
    classification = ClassificationOutput.model_validate(tkp_version.classification)
    extracted_knowledge = KnowledgeExtractionOutput.model_validate(tkp_version.extracted_knowledge)
    teaching_plan = TeachingPlanOutput.model_validate(tkp_version.teaching_plan)

    if section == "classification":
        return stage_runners.run_classification(_doc_intel(job), job.teaching_context)
    if section == "extracted_knowledge":
        return stage_runners.run_knowledge_extraction(_doc_intel(job))
    if section == "teaching_plan":
        return stage_runners.run_teaching_planner(classification, extracted_knowledge, job.teaching_context)
    if section == "period_content":
        return stage_runners.run_content_generation(teaching_plan, extracted_knowledge, classification.language)
    if section == "activities":
        return stage_runners.run_activity_generation(teaching_plan, extracted_knowledge, classification.language)
    if section == "assessments":
        return stage_runners.run_assessment_generation(teaching_plan, extracted_knowledge, classification.language)
    if section == "learning_gaps":
        return stage_runners.run_gap_analysis(extracted_knowledge, classification.language)

    raise RegenerationError(f"Section '{section}' is not regeneratable")


def _render_pdfs(tkp_version: TKPVersion) -> dict:
    tkp = TeacherKnowledgePackage.model_validate(
        {
            "job_id": str(tkp_version.job_id),
            "version": tkp_version.version or 1,
            "published_at": tkp_version.published_at or datetime.now(timezone.utc),
            **{name: getattr(tkp_version, name) for name in (*REGENERATABLE_SECTIONS, "validation_report")},
        }
    )
    storage = get_storage()
    return {
        "lesson_plans": render_lesson_plans(tkp, storage),
        "teacher_guide": render_teacher_guide(tkp, storage),
        "assessment_book": render_assessment_book(tkp, storage),
    }


def regenerate_section(db: Session, tkp_version: TKPVersion, section: str) -> TKPVersion:
    if section not in REGENERATABLE_SECTIONS:
        raise RegenerationError(f"Section '{section}' is not regeneratable")

    job = db.get(Job, tkp_version.job_id)
    if job is None:
        raise RegenerationError(f"Parent job {tkp_version.job_id} not found")

    setattr(tkp_version, section, _regenerate_field(section, tkp_version, job))

    validation_report = ValidationReport(
        schema_check=schema_check.check(tkp_version.classification, ClassificationOutput),
        grounding_check=grounding_check.check(
            KnowledgeExtractionOutput.model_validate(tkp_version.extracted_knowledge),
            PeriodContentOutput.model_validate(tkp_version.period_content),
            ActivityGenerationOutput.model_validate(tkp_version.activities),
            AssessmentGenerationOutput.model_validate(tkp_version.assessments),
            GapAnalysisOutput.model_validate(tkp_version.learning_gaps),
            # a regenerated extraction is checked against the same parsed source
            _doc_intel(job) if "document_intelligence" in job.stage_results else None,
        ),
        answer_check=answer_check.check(AssessmentGenerationOutput.model_validate(tkp_version.assessments)),
        completeness_check=consistency_check.check_completeness(
            TeachingPlanOutput.model_validate(tkp_version.teaching_plan),
            PeriodContentOutput.model_validate(tkp_version.period_content),
            ActivityGenerationOutput.model_validate(tkp_version.activities),
            AssessmentGenerationOutput.model_validate(tkp_version.assessments),
        ),
        consistency_check=consistency_check.check_consistency(
            TeachingPlanOutput.model_validate(tkp_version.teaching_plan),
            PeriodContentOutput.model_validate(tkp_version.period_content),
            ActivityGenerationOutput.model_validate(tkp_version.activities),
            AssessmentGenerationOutput.model_validate(tkp_version.assessments),
        ),
    )
    tkp_version.validation_report = validation_report.model_dump(mode="json")
    # Without this the downloadable PDFs keep showing the pre-regeneration text.
    tkp_version.pdf_paths = _render_pdfs(tkp_version)

    db.commit()
    db.refresh(tkp_version)
    return tkp_version
