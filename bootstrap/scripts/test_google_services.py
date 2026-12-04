"""The Google bootstrap's calls are counted against the bootstrap project (user_project_override), and Google refuses a call
through a service that is off there, after an apply has made half of what it should. So every service that a resource or a
data source of the bootstrap is made or read through has to be in services.json's "bootstrap" list, which run.sh turns on
before Terraform starts. A new kind of resource fails here until its service is named below and on the list."""

import json
import pathlib
import re
import unittest

STACK = pathlib.Path(__file__).resolve().parent.parent / "gcp"
SERVICES = json.loads((STACK / "services.json").read_text())

# Each kind of resource or data source of Google's provider, by the start of its name, and the services it goes through.
# The longest start that fits wins.
THROUGH = {
    "google_bigquery_": {"bigquery"},
    "google_billing_budget": {"billingbudgets"},
    "google_iam_testable_permissions": {"iam"},
    "google_iam_workload_identity_pool": {"iam", "sts"},
    "google_logging_": {"logging"},
    "google_monitoring_": {"monitoring"},
    # Its billing account is read through Cloud Billing.
    "google_project": {"cloudresourcemanager", "cloudbilling"},
    "google_project_iam_custom_role": {"iam"},
    "google_project_iam_": {"cloudresourcemanager"},
    "google_pubsub_": {"pubsub"},
    "google_secret_manager_": {"secretmanager"},
    # GitHub's identities become these accounts through the IAM Credentials API.
    "google_service_account": {"iam", "iamcredentials"},
    "google_storage_": {"storage"},
}


def kinds():
    """Every kind of resource and data source of Google's provider in the stack."""
    found = set()
    for path in sorted(STACK.glob("*.tf")):
        text = re.sub(r"(?m)^\s*#.*$", "", path.read_text())
        found |= set(re.findall(r'^(?:resource|data)\s+"(google[a-z0-9_]*)"', text, re.M))
    return found


def needed(kind):
    starts = sorted((start for start in THROUGH if kind.startswith(start)), key=len)
    return THROUGH[starts[-1]] if starts else None


class BootstrapServices(unittest.TestCase):
    def test_every_kind_is_known(self):
        unknown = sorted(kind for kind in kinds() if needed(kind) is None)
        self.assertEqual(unknown, [], "Name the service it goes through in THROUGH, and put that on services.json's bootstrap list.")

    def test_the_bootstrap_project_has_every_service_that_they_go_through(self):
        wanted = set().union(*(needed(kind) or set() for kind in kinds()))
        self.assertEqual(wanted - set(SERVICES["bootstrap"]), set())

    def test_the_list_is_sorted_and_has_nothing_unused(self):
        listed = SERVICES["bootstrap"]
        self.assertEqual(listed, sorted(set(listed)))
        wanted = set().union(*(needed(kind) or set() for kind in kinds()))
        self.assertEqual(set(listed) - wanted, set(), "A service on the list that nothing of the bootstrap goes through.")

    def test_it_finds_them(self):
        found = kinds()
        self.assertGreater(len(found), 15)
        self.assertIn("google_pubsub_topic", found)
        self.assertIn("google_project", found)


if __name__ == "__main__":
    unittest.main()
