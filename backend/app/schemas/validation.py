from pydantic import BaseModel, Field


class SchemaCheckResult(BaseModel):
    passed: bool
    errors: list[str]


class GroundingViolation(BaseModel):
    claim: str
    location: str = Field(description="where in the TKP the ungrounded claim was found")
    reason: str


class GroundingCheckResult(BaseModel):
    passed: bool
    violations: list[GroundingViolation]


class CompletenessCheckResult(BaseModel):
    passed: bool
    missing_items: list[str]


class ConsistencyCheckResult(BaseModel):
    passed: bool
    conflicts: list[str] = Field(description="cross-period inconsistencies found, e.g. contradictory definitions")


class AnswerCheckResult(BaseModel):
    passed: bool
    issues: list[str]


class ValidationReport(BaseModel):
    schema_check: SchemaCheckResult
    grounding_check: GroundingCheckResult
    completeness_check: CompletenessCheckResult
    consistency_check: ConsistencyCheckResult
    # Optional so reports stored before this check existed still load.
    answer_check: AnswerCheckResult | None = None

    @property
    def passed(self) -> bool:
        return (
            self.schema_check.passed
            and self.grounding_check.passed
            and self.completeness_check.passed
            and self.consistency_check.passed
            and (self.answer_check is None or self.answer_check.passed)
        )
