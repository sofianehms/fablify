import tempfile
import unittest
from pathlib import Path

from scripts.fablify import transcript


FIXTURES = Path(__file__).parent / "fixtures" / "transcripts"


class TranscriptTests(unittest.TestCase):
    def test_fixtures(self):
        for name, claim, proof in (
            ("claim_without_proof", True, False),
            ("claim_with_proof", True, True),
            ("no_claim", False, False),
            ("negation", False, False),
            ("corrupted_line", True, False),
        ):
            with self.subTest(name=name):
                entries = transcript.read_entries(FIXTURES / f"{name}.jsonl")
                message = [entry["text"] for entry in entries if entry["type"] == "text"][-1]
                self.assertEqual(transcript.claims_success(message), claim)
                self.assertEqual(transcript.has_test_evidence(entries), proof)

    def test_claim_phrases_and_negations(self):
        for text in (
            "ALL TESTS PASS.", "Tests passed.", "All green.", "Everything passes.",
            "TOUS LES TESTS PASSENT.", "Les tests ont réussi.",
        ):
            with self.subTest(text=text):
                self.assertTrue(transcript.claims_success(text))
        for text in (
            "Not all tests pass.", "The tests didn't pass.", "Not all green.",
            "Not everything passes.", "Pas tous les tests passent.", "Les tests ne passent pas.",
        ):
            with self.subTest(text=text):
                self.assertFalse(transcript.claims_success(text))

    def test_test_commands_and_edit_order(self):
        for command in (
            "pytest", "python -m pytest -q", "python3 -m unittest", "unittest",
            "npm test", "npx vitest", "jest", "go test", "cargo test", "make test",
            "tox", "cd app && .venv/bin/pytest",
            "PYTHONDONTWRITEBYTECODE=1 python -m pytest -q",
            """cd app && LABEL='a ; b' CI=1 ".venv/bin/pytest" -q""",
            "echo setup\nCI=1 npm test",
            "CI=1 \\\npython3 -m unittest",
        ):
            with self.subTest(command=command):
                bash = {"type": "tool_use", "name": "Bash", "input": {"command": command}}
                self.assertTrue(transcript.has_test_evidence([bash]))
                for tool in ("Edit", "Write", "MultiEdit"):
                    edit = {"type": "tool_use", "name": tool}
                    self.assertFalse(transcript.has_test_evidence([bash, edit]))
                    self.assertTrue(transcript.has_test_evidence([bash, edit, bash]))
        for command in (
            "echo pytest", "python pytest.py", "npm run build", "pytest_report",
            "echo 'x' ';' pytest", 'echo "&&" pytest', r"echo \; pytest",
            "echo '(' pytest ')'", "echo x # ; pytest",
            "echo >& pytest", "echo CI=1 pytest",
            "'CI=1' pytest", "CI='; pytest'",
        ):
            with self.subTest(command=command):
                bash = {"type": "tool_use", "name": "Bash", "input": {"command": command}}
                self.assertFalse(transcript.has_test_evidence([bash]))

    def test_only_reads_tail(self):
        old = (FIXTURES / "claim_with_proof.jsonl").read_bytes()
        new = (FIXTURES / "no_claim.jsonl").read_bytes()
        with tempfile.TemporaryDirectory(dir=FIXTURES.parent.parent.parent) as directory:
            path = Path(directory) / "tail.jsonl"
            path.write_bytes(old + b"x" * (2 * 1024 * 1024) + b"\n" + new)
            self.assertEqual(
                transcript.read_entries(path), transcript.read_entries(FIXTURES / "no_claim.jsonl"),
            )

    def test_keeps_complete_record_at_tail_cutoff(self):
        fixture = FIXTURES / "claim_with_proof.jsonl"
        proof = fixture.read_bytes().splitlines(keepends=True)[-1]
        self.assertEqual(transcript.TAIL_LIMIT, 2 * 1024 * 1024)
        with tempfile.TemporaryDirectory(dir=FIXTURES.parent.parent.parent) as directory:
            path = Path(directory) / "tail.jsonl"
            path.write_bytes(b"ignored\n" + proof + b"x" * (2 * 1024 * 1024 - len(proof)))
            self.assertTrue(transcript.has_test_evidence(transcript.read_entries(path)))
