"""End-to-end tests: real nasm + ld + gdb (skipped when they are not installed)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HAVE_TOOLS = all(shutil.which(t) for t in ("nasm", "ld", "gdb"))

ADD = """
section .data
result dd 0
section .text
global _start
_start:
    mov eax, edi
    add eax, esi
    mov [result], eax
    mov rax, 60
    xor rdi, rdi
    syscall
"""
HELLO = """
section .data
msg db "Hello", 10
section .text
global _start
_start:
    mov rax, 1
    mov rdi, 1
    mov rsi, msg
    mov rdx, 6
    syscall
    mov rax, 60
    xor rdi, rdi
    syscall
"""
EXIT_GROUP = """
section .data
v dq 0
section .text
global _start
_start:
    mov qword [v], 7
    mov rax, 231
    xor rdi, rdi
    syscall
"""
LOOP = "section .text\nglobal _start\n_start:\n    jmp _start\n"
SEGV = "section .text\nglobal _start\n_start:\n    mov rax, [0]\n"
INCBIN = 'section .data\nx incbin "/etc/passwd"\nsection .text\nglobal _start\n_start:\n    mov rax,60\n    syscall\n'


def tc(id_, **kw):
    kw["id"] = id_
    return kw


def run_checker(asm, cases, timeout="2"):
    work = tempfile.mkdtemp(prefix="chk")
    try:
        src = os.path.join(work, "source")
        os.makedirs(src)
        with open(os.path.join(src, "solution.asm"), "w") as f:
            f.write(asm)
        with open(os.path.join(src, "test_cases.json"), "w") as f:
            json.dump({"id": "x", "unitId": 1, "testCases": cases}, f)
        env = dict(os.environ, CHECKER_INPUT_DIR=src, CHECKER_OUTPUT_DIR=src, CHECKER_TMP_DIR=work, CHECKER_TEST_TIMEOUT=timeout, PYTHONPATH=ROOT)
        subprocess.run([sys.executable, "-m", "checker.main"], cwd=work, env=env, check=True, capture_output=True, timeout=120)
        with open(os.path.join(src, "results.json")) as f:
            return json.load(f)
    finally:
        shutil.rmtree(work, ignore_errors=True)


@unittest.skipUnless(HAVE_TOOLS, "nasm/ld/gdb are not installed")
class CheckerTest(unittest.TestCase):
    def test_memory_and_registers(self):
        r = run_checker(ADD, [tc("t1", initialState={"$rdi": 10, "$rsi": 15}, expectedState={"&result:int": 25}),
                              tc("t2", initialState={"$rdi": -3, "$rsi": 1}, expectedState={"&result:int": -2})])
        self.assertTrue(r["accepted"], r)
        self.assertEqual(r["passedTests"], 2)

    def test_wrong_answer(self):
        r = run_checker(ADD, [tc("t1", initialState={"$rdi": 1, "$rsi": 1}, expectedState={"&result:int": 5})])
        self.assertFalse(r["accepted"])
        self.assertEqual(r["results"][0]["actualState"]["&result:int"], 2)

    def test_stdout(self):
        r = run_checker(HELLO, [tc("t1", expectedStdout=["Hello"])])
        self.assertTrue(r["accepted"], r)

    def test_exit_group(self):
        r = run_checker(EXIT_GROUP, [tc("t1", expectedState={"&v:long": 7})])
        self.assertTrue(r["accepted"], r)

    def test_compilation_error(self):
        r = run_checker("this is not assembler", [tc("t1", expectedState={"$rax": 1})])
        self.assertTrue(r["compilationError"])
        self.assertFalse(r["accepted"])

    def test_timeout(self):
        r = run_checker(LOOP, [tc("t1", expectedState={"$rax": 1})], timeout="1")
        res = r["results"][0]
        self.assertTrue(res["timeoutReached"], r)
        self.assertFalse(r["accepted"])

    def test_runtime_error(self):
        r = run_checker(SEGV, [tc("t1", expectedState={"$rax": 1})])
        res = r["results"][0]
        self.assertTrue(res["error"], r)
        self.assertIn("SIGSEGV", res["errorInfo"])

    def test_file_inclusion_is_rejected(self):
        r = run_checker(INCBIN, [tc("t1", expectedState={"$rax": 60})])
        self.assertTrue(r["compilationError"], r)

    def test_gdb_injection_in_test_case_is_rejected(self):
        r = run_checker(ADD, [tc("t1", expectedState={"$rax; shell id": 1})])
        self.assertTrue(r["checkerError"], r)

    def test_no_expectations_is_checker_error(self):
        r = run_checker(ADD, [tc("t1")])
        self.assertTrue(r["checkerError"], r)



class NullFieldsTest(unittest.TestCase):
    def test_backend_nulls_are_treated_as_empty(self):
        from checker.models import ExerciseTestCase

        case = ExerciseTestCase.from_dict({"id": "test_1", "description": None, "initialState": None,
                                           "expectedState": None, "stdin": None, "expectedStdout": ["ok"]})
        self.assertEqual((case.initial_state, case.expected_state, case.stdin), ({}, {}, []))


if __name__ == "__main__":
    unittest.main()
