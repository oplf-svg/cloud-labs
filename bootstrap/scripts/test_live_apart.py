"""The live feed stays through the night. These fail if anything of the night could touch it or list its state. (The census
role of cloud-labs' night sees the names of all resource groups, this one's too, and nothing in them.)"""

import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SUBJECTS = json.loads((ROOT / "bootstrap/subjects.json").read_text())
LIVE = json.loads((ROOT / "bootstrap/live.json").read_text())
GROUP, CONTAINER = "rg-cloud-labs-live", "cloud-labs-live"


def text(path):
    return (ROOT / path).read_text(encoding="utf-8")


def without_comments(source):
    return re.sub(r"(?m)^\s*#.*\n", "", source)


class LiveApart(unittest.TestCase):
    def test_it_is_declared_as_staying_on_azure_only(self):
        stacks = {stack["name"]: stack for stack in json.loads(text("stacks.json"))["stacks"]}
        self.assertEqual((stacks["live"]["clouds"], stacks["live"]["night"]), (["azure"], "stays"))

    def test_no_repo_of_the_night_has_its_name(self):
        # Each repo's night may delete in rg-<repo> and write the container <repo>. A repo called cloud-labs-live would reach both.
        self.assertNotIn(CONTAINER, SUBJECTS)
        self.assertNotIn(GROUP.removeprefix("rg-"), SUBJECTS)

    def test_its_identity_is_never_one_of_the_night(self):
        self.assertEqual(LIVE, {"cloud-labs": {"live": "repo:oplf-svg@228823995/cloud-labs@1469385611:environment:live:ref:refs/heads/main"}})
        night = {subject for tiers in SUBJECTS.values() for subject in tiers.values()}
        self.assertFalse(night & {subject for some in LIVE.values() for subject in some.values()})

    def test_its_state_is_in_a_container_that_the_night_does_not_list(self):
        versions = without_comments(text("live/infra/versions.tf"))
        self.assertRegex(versions, rf'container_name\s*=\s*"{CONTAINER}"')
        night = text("bootstrap/scripts/night.py")
        # The night lists the container of its own repo, and no other.
        self.assertEqual(re.findall(r"blob\.core\.windows\.net/\{([a-z_]+)\}\?restype=container", night), ["repo"])
        self.assertNotIn(CONTAINER, night)

    def test_the_bootstrap_gives_the_night_nothing_of_it(self):
        live = without_comments(text("bootstrap/azure/live.tf"))
        # What is given on the group and the container, and to whom.
        given = re.findall(r'resource "azurerm_role_assignment" "([a-z_]+)" \{(.*?)\n\}', live, re.S)
        self.assertEqual({name for name, _ in given}, {"live", "live_grants", "live_register", "live_state", "live_look", "live_look_state", "live_stop"})
        for name, body in given:
            with self.subTest(name):
                self.assertNotRegex(body, r"destroy|nightly|census")
                principal = re.search(r"principal_id\s*=\s*(\S+)", body).group(1)
                self.assertIn(principal, {
                    "azurerm_user_assigned_identity.live.principal_id",
                    'azurerm_user_assigned_identity.ci["cloud-labs/plan"].principal_id',
                    "azurerm_user_assigned_identity.live_stop.principal_id",
                })
        # The plan identity only reads there.
        for name in ("live_look", "live_look_state"):
            body = dict(given)[name]
            self.assertRegex(body, r"azurerm_role_definition\.plan\.|Storage Blob Data Reader")
        permissions = without_comments(text("bootstrap/azure/permissions.tf"))
        # The night's identities are given rights on rg-<repo> of their own repo only.
        destroy = re.search(r'resource "azurerm_role_assignment" "destroy" \{(.*?)\n\}', permissions, re.S).group(1)
        self.assertIn("scope              = azurerm_resource_group.repo[each.value.repo].id", destroy)
        self.assertNotIn("live", permissions.replace("live_", ""))

    def test_the_night_workflow_does_not_name_it(self):
        self.assertNotRegex(text(".github/workflows/nightly-destroy.yml").lower(), "live")
        self.assertNotRegex(text("bootstrap/scripts/night.py").lower(), r"\blive\b|cloud-labs-live")


if __name__ == "__main__":
    unittest.main()
