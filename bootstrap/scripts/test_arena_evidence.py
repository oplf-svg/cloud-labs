"""Who may read the arena's results (bootstrap/aws/arena.tf): the plan alone among the pipelines, the rounds of that one bucket, and no
pipeline the pages' bucket, whose files are written again and again and are no evidence."""
import pathlib
import re
import unittest

RIGHTS = (pathlib.Path(__file__).resolve().parents[1] / "aws" / "arena.tf").read_text(encoding="utf-8")


def statement(sid):
    found = re.search(rf'Sid\s*=\s*"{sid}"\n(.*?)\n      \}},', RIGHTS, re.S)
    assert found, sid
    return " ".join(found.group(1).split())


class ArenaEvidence(unittest.TestCase):
    def test_the_plan_reads_the_rounds_of_the_results_bucket_by_its_exact_name(self):
        said = statement("ReadTheResults")
        self.assertIn('Action = ["s3:GetObject"] Resource = "${local.arena_results_arn}/rounds/*"', said)
        self.assertIn('arena_results_arn = "arn:aws:s3:::arena-results-${random_id.suffix.hex}"', RIGHTS)

    def test_the_plan_lists_the_rounds_and_nothing_else_of_the_bucket(self):
        said = statement("ListTheResults")
        self.assertIn('Action = ["s3:ListBucket"] Resource = local.arena_results_arn Condition = { StringLike = { "s3:prefix" = "rounds/*" } }', said)

    def test_no_other_pipeline_reads_a_result(self):
        said = statement("OnlyThePlanReadsAResult")
        self.assertIn('Effect = "Deny" Action = "s3:GetObject" Resource = local.arena_bucket_and_all', said)
        self.assertIn('ArnNotEquals = { "aws:PrincipalArn" = local.role_arns["cloud-labs/plan"] }', said)


if __name__ == "__main__":
    unittest.main()
