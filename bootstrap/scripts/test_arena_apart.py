"""The arena's folder and the bootstrap's rights for it have to name the same things. No AWS and no Terraform: the files are read."""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


class ArenaApart(unittest.TestCase):
    def setUp(self):
        self.rights = read("bootstrap/aws/arena.tf")
        self.arena = "".join(path.read_text(encoding="utf-8") for path in sorted((ROOT / "arena" / "infra").glob("*.tf")))

    def test_the_rights_know_every_table_and_function_of_the_arena(self):
        tables = set(re.findall(r'resource "aws_dynamodb_table" "\w+" \{[^}]*?name += "arena-(\w+)"', self.arena))
        self.assertTrue(tables)
        listed = re.search(r'arena_tables += \{ for name in \[([^\]]*)\]', self.rights).group(1)
        self.assertEqual(tables, set(re.findall(r'"(\w+)"', listed)))
        functions = set(re.findall(r'function_name += "arena-(\w+)"', self.arena))
        # The other four are made by one block, over the set of names.
        functions |= set(re.findall(r'"(\w+)"', re.search(r'functions += toset\(\[([^\]]*)\]', self.arena).group(1)))
        names = re.search(r"arena_role_names = \{(.*?)\n  \}", self.rights, re.S).group(1)
        self.assertLessEqual(functions, set(re.findall(r'"arena-(\w+)"', names)))

    def test_every_role_that_the_arena_names_is_made(self):
        names = set(re.findall(r'"(arena-[\w-]+)"', re.search(r"arena_role_names = \{(.*?)\n  \}", self.rights, re.S).group(1)))
        # The arena writes a role as "${local.role}door": the prefix says where the roles are.
        self.assertRegex(self.arena, r'role += "arn:aws:iam::\$\{[^}]+\}:role/workload/arena-"')
        used = {f"arena-{name}" for name in re.findall(r'"\$\{local\.role\}([\w-]+)"', self.arena)}
        self.assertTrue(used)
        self.assertLessEqual(used, names)

    def test_one_subject_for_the_environment_arena(self):
        self.assertEqual(json.loads(read("bootstrap/arena.json")),
                         {"cloud-labs": {"arena": "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:arena:ref:refs/heads/main"}})

    def test_every_pipeline_role_the_nights_too_is_kept_off_it(self):
        attached = re.search(r'resource "aws_iam_role_policy_attachment" "arena_apart" \{(.*?)\n\}', self.rights, re.S).group(1)
        self.assertRegex(attached, r"for_each\s*=\s*local\.identities\b")
        self.assertRegex(attached, r"policy_arn\s*=\s*aws_iam_policy\.arena_apart\.arn")


if __name__ == "__main__":
    unittest.main()
