import math
import os
import re
import resource
import signal
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Tuple

from checker import config, memory_types
from checker.models import ExerciseTestCase, TestCaseResult, REGISTERS, MAX_TOTAL_TEXT

MAX_GDB_OUTPUT = 1024 * 1024
MAX_STDOUT = 256 * 1024
MAX_ASM_SOURCE = 512 * 1024
PROCESS_TIMEOUT = 10
SYMBOL_RE = re.compile(r"&([A-Za-z_][A-Za-z0-9_]*)(?::([a-z]+))?\Z")


def _limits(cpu_seconds: int = PROCESS_TIMEOUT + 2) -> None:
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_GDB_OUTPUT, MAX_GDB_OUTPUT))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
    address_space = 1024 * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (address_space, address_space))


def _kill_process_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def remove_files(files: List[str]) -> None:
    for file_path in files:
        try:
            if os.path.isfile(file_path):
                os.remove(file_path)
        except OSError:
            pass


def _validate_key(key: str) -> None:
    if key in REGISTERS:
        return

    match = SYMBOL_RE.fullmatch(key) if isinstance(key, str) else None
    if not match:
        raise ValueError(f"Invalid state key: {key!r}")

    type_name = match.group(2) or "uchar"
    if type_name not in memory_types.MEMORY_TYPES:
        raise ValueError(f"Unsupported memory type: {type_name}")


def _validate_number(value: Any) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("GDB state values must be numeric")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("GDB state values must be finite")
    if abs(value) > 1e15:
        raise ValueError("GDB state value out of range")


def _run_limited(args: List[str], timeout: int) -> subprocess.CompletedProcess:
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            close_fds=True,
            start_new_session=True,
            preexec_fn=lambda: _limits(timeout + 1),
        )
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_process_group(process.pid)
            process.wait()
            raise
        finally:
            _kill_process_group(process.pid)

        output.seek(0)
        diagnostic = output.read(MAX_GDB_OUTPUT).decode("utf-8", errors="replace")

    return subprocess.CompletedProcess(args, process.returncode, diagnostic, "")


_FORBIDDEN_ASM_DIRECTIVES = re.compile(
    r"(?im)^[ \t]*(?:(?:[\w.$#@~?]+):?[ \t]+)?"
    r"(?:%[ \t]*(?:include|pathsearch|depend)\b|incbin\b)|%![ \t]*|%[ \t]*\{?[ \t]*!"
)


def source_is_allowed(asm_path: str) -> bool:
    try:
        with open(asm_path, "r", encoding="utf-8", errors="replace") as source:
            return not _FORBIDDEN_ASM_DIRECTIVES.search(source.read(MAX_ASM_SOURCE + 1))
    except OSError:
        return False


def _clean_diagnostic(text: str, asm_path: str, obj_path: str) -> str:
    """Сообщения nasm/ld без внутренних путей песочницы."""
    text = text.replace(asm_path, "solution.asm").replace(obj_path, "solution.o")
    return text.replace("\x00", "").strip()[:2000]


def compile_and_link(
    asm_path: str,
    obj_path: str,
    exec_path: str,
    diagnostics: Optional[List[str]] = None,
) -> bool:
    if not source_is_allowed(asm_path):
        if diagnostics is not None:
            diagnostics.append("Директивы %include, incbin и %! запрещены.")
        return False
    try:
        if os.path.getsize(asm_path) > MAX_ASM_SOURCE:
            return False

        compile_result = _run_limited(
            ["nasm", "-g", "-f", "elf64", asm_path, "-o", obj_path],
            PROCESS_TIMEOUT,
        )
        if compile_result.returncode != 0:
            if diagnostics is not None:
                diagnostics.append(_clean_diagnostic(compile_result.stdout, asm_path, obj_path))
            return False

        link_result = _run_limited(
            ["ld", obj_path, "-o", exec_path],
            PROCESS_TIMEOUT,
        )
        if link_result.returncode != 0 and diagnostics is not None:
            diagnostics.append(_clean_diagnostic(link_result.stdout, asm_path, obj_path))
        return link_result.returncode == 0

    except (OSError, subprocess.TimeoutExpired):
        return False


def _parse_memory_key(key: str) -> Tuple[str, str]:
    _validate_key(key)
    match = SYMBOL_RE.fullmatch(key)
    if not match:
        raise ValueError(f"Invalid memory key: {key}")

    return match.group(1), match.group(2) or "uchar"


def _append_gdb_initial_state_commands(
    gdb_commands: List[str],
    initial_state: Dict[str, Any],
) -> None:
    for key, value in initial_state.items():
        _validate_key(key)
        _validate_number(value)

        if key in REGISTERS:
            gdb_commands.append(f"set {key} = {value}")
        else:
            var_address, type_name = _parse_memory_key(key)
            c_type = memory_types.MEMORY_TYPES[type_name][0]
            gdb_commands.append(
                f"set {{{c_type}}}&{var_address} = {value}"
            )


def _append_gdb_expected_state_commands(
    gdb_commands: List[str],
    expected_state: Dict[str, Any],
) -> None:
    for key in expected_state:
        _validate_key(key)

        # The label contains only a fixed prefix and a validated key.
        label = f"RESULT_{key}:"
        if key in REGISTERS:
            gdb_commands.append(
                f'printf "{label} %ld\\n", (long){key}'
            )
        else:
            var_address, type_name = _parse_memory_key(key)
            c_type, fmt, cast, _ = memory_types.MEMORY_TYPES[type_name]
            gdb_commands.append(
                f'printf "{label} {fmt}\\n", {cast}{{{c_type}}}&{var_address}'
            )


def _prepare_gdb_commands(
    stdin_path: str,
    stdout_path: str,
    initial_state: Dict[str, Any],
    expected_state: Dict[str, Any],
) -> List[str]:
    commands = [
        "set confirm off",
        "set pagination off",
        "set disable-randomization off",
        "tbreak _start",
        f"run < {stdin_path} > {stdout_path}",
    ]

    _append_gdb_initial_state_commands(commands, initial_state)
    commands.extend(["catch syscall exit exit_group", "continue"])
    if "$rax" in expected_state:
        # на входе в syscall ядро уже положило в rax -ENOSYS, номер вызова лежит в orig_rax
        commands.extend([
            "if $rax == -38 && ($orig_rax == 60 || $orig_rax == 231)",
            "set $rax = $orig_rax",
            "end",
        ])
    _append_gdb_expected_state_commands(commands, expected_state)
    commands.append("quit")
    return commands


def _execute_gdb(
    gdb_logic_path: str,
    exec_file: str,
    stdout_path: str,
    expected_state: Dict[str, Any],
    timeout: int,
) -> Tuple[List[str], Dict[str, Any], Optional[str], bool]:
    gdb_timeout = min(timeout, PROCESS_TIMEOUT)

    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(
            ["gdb", "-batch", "-q", "-nx", "-x", gdb_logic_path, exec_file],
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            close_fds=True,
            start_new_session=True,
            preexec_fn=lambda: _limits(gdb_timeout + 5),
        )
        try:
            process.wait(timeout=gdb_timeout)
        except subprocess.TimeoutExpired:
            _kill_process_group(process.pid)
            process.wait()
            raise
        finally:
            _kill_process_group(process.pid)

        output.seek(0)
        full_gdb_output = output.read(MAX_GDB_OUTPUT).decode(
            "utf-8", errors="replace"
        )

    if os.path.exists(stdout_path):
        if os.path.getsize(stdout_path) > MAX_STDOUT:
            return [], {}, "Output Limit Exceeded", False

        with open(stdout_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read(MAX_STDOUT + 1)

        if len(content.encode("utf-8")) > MAX_STDOUT:
            return [], {}, "Output Limit Exceeded", False

        actual_stdout = [
            line.strip()
            for line in content.replace("\x00", "").splitlines()
            if line.strip()
        ]
    else:
        actual_stdout = []

    actual_state: Dict[str, Any] = {}

    for key in expected_state:
        _validate_key(key)
        match = re.search(
            rf"RESULT_{re.escape(key)}: ([^\s]+)",
            full_gdb_output,
        )
        if not match:
            continue

        raw_value = match.group(1)
        py_type = (
            memory_types.MEMORY_TYPES[_parse_memory_key(key)[1]][3]
            if key.startswith("&")
            else int
        )

        try:
            actual_state[key] = py_type(raw_value)
        except (ValueError, OverflowError):
            pass

    error_info = None
    if "Program received signal" in full_gdb_output:
        error_match = re.search(
            r"Program received signal (SIG\w+, [\w\s]+)",
            full_gdb_output,
        )
        error_info = error_match.group(1) if error_match else "Runtime Error"

    if process.returncode != 0 and error_info is None:
        error_info = "Debugger execution failed"

    return actual_stdout, actual_state, error_info, False


def _values_match(key: str, actual: Any, expected: Any) -> bool:
    if actual is None:
        return False

    if key.startswith("&"):
        _, type_name = _parse_memory_key(key)
        if type_name == "float":
            return math.isclose(
                float(actual), float(expected),
                rel_tol=1e-5, abs_tol=1e-6,
            )
        if type_name == "double":
            return math.isclose(
                float(actual), float(expected),
                rel_tol=1e-9, abs_tol=1e-12,
            )

    return actual == expected


def validate_test_case(test_case: ExerciseTestCase) -> None:
    if not test_case.expected_state and not test_case.expected_stdout:
        raise ValueError(
            f"Test case '{test_case.id}' has no expectations "
            "(expectedState or expectedStdout)"
        )


def run_test_case(exec_file: str, test_case: ExerciseTestCase) -> TestCaseResult:
    input_str = "\n".join(test_case.stdin)
    if test_case.stdin:
        input_str += "\n"

    if len(input_str.encode("utf-8")) > MAX_TOTAL_TEXT:
        raise ValueError("Test stdin is too large")

    with open(config.STDIN_PATH, "w", encoding="utf-8") as f:
        f.write(input_str)

    try:
        commands = _prepare_gdb_commands(
            config.STDIN_PATH,
            config.STDOUT_PATH,
            test_case.initial_state,
            test_case.expected_state,
        )

        with open(config.GDB_LOGIC_PATH, "w", encoding="utf-8") as f:
            f.write("\n".join(commands))

        try:
            actual_stdout, actual_state, err_info, is_timeout = _execute_gdb(
                config.GDB_LOGIC_PATH,
                exec_file,
                config.STDOUT_PATH,
                test_case.expected_state,
                config.TEST_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            actual_stdout, actual_state = [], {}
            err_info, is_timeout = "Time Limit Exceeded", True

    finally:
        remove_files([
            config.GDB_LOGIC_PATH,
            config.STDIN_PATH,
            config.STDOUT_PATH,
        ])

    # actual lines are stripped and blank ones dropped, so compare the expectation the same way
    stdout_passed = actual_stdout == [
        line.strip() for line in test_case.expected_stdout if line.strip()
    ]
    state_passed = all(
        _values_match(key, actual_state.get(key), expected)
        for key, expected in test_case.expected_state.items()
    )

    has_error = err_info is not None or is_timeout
    return TestCaseResult(
        test_id=test_case.id,
        passed=state_passed and stdout_passed and not has_error,
        timeout_reached=is_timeout,
        error=has_error,
        error_info=err_info,
        actual_state=actual_state,
        expected_state=test_case.expected_state,
        actual_stdout=actual_stdout,
        expected_stdout=test_case.expected_stdout,
    )
