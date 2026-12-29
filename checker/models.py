import math
import re
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

from checker import memory_types

REGISTERS = {
    "$rax", "$eax", "$ax", "$al", "$ah",
    "$rbx", "$ebx", "$bx", "$bl", "$bh",
    "$rcx", "$ecx", "$cx", "$cl", "$ch",
    "$rdx", "$edx", "$dx", "$dl", "$dh",
    "$rsi", "$esi", "$si", "$sil",
    "$rdi", "$edi", "$di", "$dil",
    "$rbp", "$ebp", "$bp", "$bpl",
    "$rsp", "$esp", "$sp", "$spl",
    *{f"${r}{suffix}" for r in range(8, 16) for suffix in ("", "d", "w", "b")},
}

SYMBOL_RE = re.compile(r"&([A-Za-z_][A-Za-z0-9_]*)(?::([a-z]+))?\Z")

MAX_TEST_CASES = 50
MAX_STATE_ENTRIES = 64
MAX_TEXT_LENGTH = 4096
MAX_TOTAL_TEXT = 65536


def _validate_text_list(value: Any, field_name: str) -> List[str]:
    if not isinstance(value, list) or len(value) > 256:
        raise ValueError(f"{field_name} must be a list of at most 256 entries")

    result = []
    total = 0

    for item in value:
        if not isinstance(item, str) or len(item) > MAX_TEXT_LENGTH:
            raise ValueError(f"Invalid entry in {field_name}")

        total += len(item.encode("utf-8"))
        if total > MAX_TOTAL_TEXT:
            raise ValueError(f"{field_name} is too large")

        result.append(item)

    return result


def _validate_state(value: Any, field_name: str) -> Dict[str, Any]:
    if not isinstance(value, dict) or len(value) > MAX_STATE_ENTRIES:
        raise ValueError(f"{field_name} must be an object with at most 64 entries")

    result = {}

    for key, number in value.items():
        if not isinstance(key, str):
            raise ValueError(f"{field_name} keys must be strings")

        if key.startswith("$"):
            if key not in REGISTERS:
                raise ValueError(f"Unsupported register: {key}")
        elif key.startswith("&"):
            match = SYMBOL_RE.fullmatch(key)
            if not match:
                raise ValueError(f"Invalid memory reference: {key}")

            type_name = match.group(2) or "uchar"
            if type_name not in memory_types.MEMORY_TYPES:
                raise ValueError(f"Unsupported memory type: {type_name}")
        else:
            raise ValueError(f"Invalid state key: {key}")

        if isinstance(number, bool) or not isinstance(number, (int, float)):
            raise ValueError(f"State value for {key} must be numeric")

        if isinstance(number, float) and not math.isfinite(number):
            raise ValueError(f"State value for {key} must be finite")

        if abs(number) > 1e15:
            raise ValueError(f"State value for {key} is out of range")

        result[key] = number

    return result


@dataclass
class ExerciseTestCase:
    id: str
    description: str = ""
    initial_state: Dict[str, Any] = field(default_factory=dict)
    expected_state: Dict[str, Any] = field(default_factory=dict)
    stdin: List[str] = field(default_factory=list)
    expected_stdout: List[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ExerciseTestCase":
        if not isinstance(data, dict):
            raise ValueError("Each test case must be an object")

        test_id = data.get("id", "")
        if not isinstance(test_id, (str, int)) or isinstance(test_id, bool):
            raise ValueError("Test case id must be a string or integer")

        description = data.get("description") or ""
        if not isinstance(description, str) or len(description) > 1000:
            raise ValueError("Invalid test case description")

        return cls(
            id=str(test_id)[:128],
            description=description,
            initial_state=_validate_state(data.get("initialState") or {}, "initialState"),
            expected_state=_validate_state(data.get("expectedState") or {}, "expectedState"),
            stdin=_validate_text_list(data.get("stdin") or [], "stdin"),
            expected_stdout=_validate_text_list(data.get("expectedStdout") or [], "expectedStdout"),
        )


@dataclass
class ExerciseTestCasesDocument:
    id: str
    unit_id: Optional[int] = None
    test_cases: List[ExerciseTestCase] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ExerciseTestCasesDocument":
        if not isinstance(data, dict):
            raise ValueError("Test cases document must be an object")

        raw_test_cases = data.get("testCases", [])
        if not isinstance(raw_test_cases, list):
            raise ValueError("testCases must be a list")

        if not 1 <= len(raw_test_cases) <= MAX_TEST_CASES:
            raise ValueError(f"testCases must contain 1-{MAX_TEST_CASES} tests")

        unit_id = data.get("unitId")
        if unit_id is not None and (
            isinstance(unit_id, bool) or not isinstance(unit_id, int)
        ):
            raise ValueError("unitId must be an integer")

        return cls(
            id=str(data.get("id", ""))[:128],
            unit_id=unit_id,
            test_cases=[ExerciseTestCase.from_dict(tc) for tc in raw_test_cases],
        )


@dataclass
class TestCaseResult:
    test_id: str
    passed: bool
    timeout_reached: bool
    error: bool
    error_info: Optional[str] = None
    actual_state: Dict[str, Any] = field(default_factory=dict)
    expected_state: Dict[str, Any] = field(default_factory=dict)
    actual_stdout: List[str] = field(default_factory=list)
    expected_stdout: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "testId": self.test_id,
            "passed": self.passed,
            "timeoutReached": self.timeout_reached,
            "error": self.error,
            "errorInfo": self.error_info,
            "actualState": self.actual_state,
            "expectedState": self.expected_state,
            "actualStdout": self.actual_stdout,
            "expectedStdout": self.expected_stdout,
        }


@dataclass
class CheckingReport:
    compilation_error: bool = False
    checker_error: bool = False
    checker_error_info: Optional[str] = None
    total_tests: int = 0
    passed_tests: int = 0
    accepted: bool = False
    results: List[TestCaseResult] = field(default_factory=list)

    @classmethod
    def from_results(cls, results: List[TestCaseResult]) -> "CheckingReport":
        total = len(results)
        passed = sum(1 for r in results if r.passed)
        return cls(
            total_tests=total,
            passed_tests=passed,
            accepted=(total > 0 and total == passed),
            results=results,
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "compilationError": self.compilation_error,
            "checkerError": self.checker_error,
            "checkerErrorInfo": self.checker_error_info,
            "totalTests": self.total_tests,
            "passedTests": self.passed_tests,
            "accepted": self.accepted,
            "results": [r.to_dict() for r in self.results],
        }
