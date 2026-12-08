"""Deterministic checks on answer keys. A wrong key is the costliest error a
teacher can inherit, and these need no second model to judge the first."""

import ast
import math
import operator

from app.schemas.assessment_generator import AssessmentGenerationOutput
from app.schemas.validation import AnswerCheckResult

_BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
_FUNCTIONS = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan, "radians": math.radians}


def evaluate(expression: str) -> float:
    """Arithmetic only, walked over the AST. Never eval() model output."""
    if len(expression) > 200:
        raise ValueError("expression too long")

    def walk(node: ast.AST) -> float:
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return -walk(node.operand) if isinstance(node.op, ast.USub) else walk(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ValueError("exponent too large")
            return float(_BINARY[type(node.op)](left, right))
        if isinstance(node, ast.Name) and node.id == "pi":
            return math.pi
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS:
            if len(node.args) == 1 and not node.keywords:
                return float(_FUNCTIONS[node.func.id](walk(node.args[0])))
        raise ValueError("unsupported syntax in expression")

    return walk(ast.parse(expression, mode="eval").body)


def check(assessments: AssessmentGenerationOutput) -> AnswerCheckResult:
    issues: list[str] = []
    for period in assessments.periods:
        for i, mcq in enumerate(period.mcqs, 1):
            where = f"period {period.period_number} MCQ {i}"
            options = [o.strip().casefold() for o in mcq.options]
            if len(options) < 2:
                issues.append(f"{where}: fewer than 2 options")
            if len(set(options)) != len(options):
                issues.append(f"{where}: duplicate options")
            if not 0 <= mcq.correct_option_index < len(options):
                issues.append(f"{where}: correct_option_index is out of range")

        for i, q in enumerate(period.numerical, 1):
            where = f"period {period.period_number} numerical {i}"
            if not q.answer_expression:
                issues.append(f"{where}: no expression, answer not verified")
                continue
            try:
                value = evaluate(q.answer_expression)
            except (ValueError, SyntaxError, ArithmeticError, TypeError, RecursionError):
                issues.append(f"{where}: expression could not be evaluated, answer not verified")
                continue
            allowed = max(abs(q.tolerance), abs(value) * 0.01, 1e-9)
            if abs(value - q.correct_answer) > allowed:
                issues.append(f"{where}: answer key says {q.correct_answer:g}, expression gives {value:g}")

    return AnswerCheckResult(passed=not issues, issues=issues)
