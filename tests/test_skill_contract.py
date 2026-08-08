import re
import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]
SKILL = ROOT / "skills" / "ultra-loop"
SKILL_MD = SKILL / "SKILL.md"


def _frontmatter(text: str) -> tuple[dict[str, str], str]:
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        raise AssertionError("SKILL.md must start with YAML frontmatter")
    try:
        closing = lines.index("---", 1)
    except ValueError as error:
        raise AssertionError("SKILL.md frontmatter is not closed") from error

    fields: dict[str, str] = {}
    for line in lines[1:closing]:
        key, separator, value = line.partition(":")
        if not separator:
            raise AssertionError(f"invalid frontmatter line: {line!r}")
        fields[key.strip()] = value.strip()
    return fields, "\n".join(lines[closing + 1 :])


class SkillContractTests(unittest.TestCase):
    def test_skill_is_explicit_only(self) -> None:
        data = (SKILL / "agents" / "openai.yaml").read_text(encoding="utf-8")
        self.assertIn("allow_implicit_invocation: false", data)

    def test_protocol_contains_required_backward_edges(self) -> None:
        data = (SKILL / "references" / "protocol.md").read_text(encoding="utf-8")
        self.assertIn("PLANNING -> CLARIFYING -> INTERROGATING", data)
        self.assertIn("CRITICIZING -> REVISING -> CRITICIZING", data)

    def test_worker_cannot_self_approve(self) -> None:
        data = (SKILL / "references" / "roles.md").read_text(encoding="utf-8")
        self.assertIn("A worker cannot approve its own assignment", data)

    def test_terminal_verdicts_are_closed(self) -> None:
        data = (SKILL / "references" / "schemas.md").read_text(encoding="utf-8")
        self.assertIn("Terminal verdict: `VERIFIED` or `BLOCKED`", data)

    def test_skill_stays_below_progressive_disclosure_limit(self) -> None:
        lines = SKILL_MD.read_text(encoding="utf-8").splitlines()
        self.assertLess(len(lines), 500)

    def test_frontmatter_contains_only_name_and_description(self) -> None:
        fields, _ = _frontmatter(SKILL_MD.read_text(encoding="utf-8"))
        self.assertEqual(list(fields), ["name", "description"])
        self.assertEqual(fields["name"], "ultra-loop")

    def test_description_is_a_trigger_not_a_workflow_summary(self) -> None:
        fields, _ = _frontmatter(SKILL_MD.read_text(encoding="utf-8"))
        description = fields["description"]
        self.assertTrue(description.startswith("Use when"))
        for sequence_word in (" first ", " then ", " followed by ", " after that "):
            with self.subTest(sequence_word=sequence_word):
                self.assertNotIn(sequence_word, description.lower())

    def test_every_direct_markdown_reference_exists(self) -> None:
        _, body = _frontmatter(SKILL_MD.read_text(encoding="utf-8"))
        targets = re.findall(r"\[[^\]]+\]\(([^)]+)\)", body)
        local_targets = [
            target.split("#", 1)[0]
            for target in targets
            if target and not target.startswith(("#", "http://", "https://"))
        ]
        self.assertTrue(local_targets, "SKILL.md must directly link its references")
        for target in local_targets:
            with self.subTest(target=target):
                self.assertTrue((SKILL / target).is_file(), target)


if __name__ == "__main__":
    unittest.main()
