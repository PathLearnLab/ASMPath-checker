import json
import os

from checker import config
from checker.models import CheckingReport, ExerciseTestCasesDocument
from checker.runner import compile_and_link, remove_files, run_test_case, validate_test_case


def write_result(report: CheckingReport) -> None:
    output_dir = os.path.dirname(config.RESULTS_PATH)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)

    result = report.to_dict()

    with open(config.RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=4, ensure_ascii=False)

    # Machine-readable result for the Kubernetes worker.
    print(
        "ASMPATH_RESULT=" + json.dumps(
            result,
            separators=(",", ":"),
            ensure_ascii=False,
        ),
        flush=True,
    )


def main() -> None:
    if not os.path.exists(config.TEST_CASES_PATH):
        write_result(
            CheckingReport(
                checker_error=True,
                checker_error_info=f"File {config.TEST_CASES_PATH} not found",
            )
        )
        return

    if not os.path.exists(config.SOLUTION_ASM_PATH):
        write_result(
            CheckingReport(
                checker_error=True,
                checker_error_info=f"File {config.SOLUTION_ASM_PATH} not found",
            )
        )
        return

    try:
        with open(config.TEST_CASES_PATH, "r", encoding="utf-8") as f:
            document = ExerciseTestCasesDocument.from_dict(json.load(f))
    except Exception as e:
        write_result(
            CheckingReport(
                checker_error=True,
                checker_error_info=f"Failed to parse {config.TEST_CASES_PATH}: {e}",
            )
        )
        return

    try:
        for test_case in document.test_cases:
            validate_test_case(test_case)
    except ValueError as exc:
        write_result(
            CheckingReport(
                checker_error=True,
                checker_error_info=str(exc),
            )
        )
        return

    diagnostics = []
    if not compile_and_link(config.SOLUTION_ASM_PATH, config.OBJ_FILE, config.EXEC_FILE, diagnostics):
        write_result(CheckingReport(
            compilation_error=True,
            checker_error_info="\n".join(diagnostics) or None,
        ))
        remove_files([config.OBJ_FILE, config.EXEC_FILE])
        return

    try:
        results = [run_test_case(config.EXEC_FILE, tc) for tc in document.test_cases]
        report = CheckingReport.from_results(results)
        write_result(report)
        print("Testing finished.")
    except ValueError as e:
        write_result(
            CheckingReport(
                checker_error=True,
                checker_error_info=str(e),
            )
        )
    finally:
        remove_files([config.OBJ_FILE, config.EXEC_FILE])


if __name__ == "__main__":
    main()
