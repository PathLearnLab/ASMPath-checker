import os


WORK_DIR: str = os.getenv("CHECKER_WORK_DIR", "source")
INPUT_DIR: str = os.getenv("CHECKER_INPUT_DIR", WORK_DIR)
OUTPUT_DIR: str = os.getenv("CHECKER_OUTPUT_DIR", WORK_DIR)
TMP_DIR: str = os.getenv("CHECKER_TMP_DIR", ".")

TEST_TIMEOUT: int = int(os.getenv("CHECKER_TEST_TIMEOUT", "5"))

SOLUTION_ASM_PATH: str = os.path.join(INPUT_DIR, "solution.asm")
TEST_CASES_PATH: str = os.path.join(INPUT_DIR, "test_cases.json")
RESULTS_PATH: str = os.path.join(OUTPUT_DIR, "results.json")

OBJ_FILE: str = os.getenv("CHECKER_OBJ_FILE", os.path.join(TMP_DIR, "solution.o"))
EXEC_FILE: str = os.getenv("CHECKER_EXEC_FILE", os.path.join(TMP_DIR, "solution"))

GDB_LOGIC_PATH: str = os.path.join(TMP_DIR, "gdb_logic.txt")
STDIN_PATH: str = os.path.join(TMP_DIR, "stdin_input.txt")
STDOUT_PATH: str = os.path.join(TMP_DIR, "prog_output.txt")
