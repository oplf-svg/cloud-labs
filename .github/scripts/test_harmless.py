"""harmless() keeps ids and names out of a tool's error before it reaches the public log. Each deploy folder stands alone, so each
has its own. Here: that none of them says more about the same error than the others, but for what its own cloud or tool needs."""

import ast
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
# The clouds whose codes each may say.
COPIES = {"dns": set(), "live": {"azure"}, "live-aws": {"aws"}, "live-gcp": {"gcp"}, "site": {"aws", "azure"}}
SUBSCRIPTION = "11111111-2222-3333-4444-555555555555"
ACCOUNT = "123456789012"
# What a code of AWS or Azure looks like, at the end of the pattern that finds one.
CODE = r"((?:[A-Z][a-z]+){2,7})\b"


def copies():
    found = {}
    for path in sorted(ROOT.glob("*/deploy/*.py")):
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.FunctionDef) and node.name == "harmless":
                found[path.parts[-3]] = node
    return found


def said(node, error):
    names = {"re": re}
    exec(compile(ast.Module([node], []), "harmless", "exec"), names)
    return names["harmless"](error)


def pattern(node, name):
    """The first pattern in what `name` is made from."""
    value = next(one.value for one in node.body if isinstance(one, ast.Assign) and one.targets[0].id == name)
    return next(call.args[0].value for call in ast.walk(value) if isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "findall")


# The cloud, the error, what every copy says of it, and what the copies for that cloud say besides. The names are made up.
ERRORS = [
    ("", "\x1b[31m╷\x1b[0m\n\x1b[31m│\x1b[0m \x1b[1m\x1b[31mError: \x1b[0m\x1b[1mError acquiring the state lock\x1b[0m\n│ Lock Info:\n│   ID: " + SUBSCRIPTION,
     ["Error acquiring the state lock"], []),
    ("", 'Error: Reference to undeclared resource\n\n  on main.tf line 3, in resource "aws_s3_bucket" "ContosoBucket":', ["Reference to undeclared resource"], []),
    ("", "Error: A resource group named one two three four five six seven eight nine ten ContosoLtd", ["A resource group named one two three four five six"], []),
    ("aws", "Error: creating IAM Role (ContosoDeployRole): operation error IAM: CreateRole, https response error StatusCode: 409, RequestID: 0a1b-2c3d, EntityAlreadyExists: Role with name ContosoDeployRole already exists.",
     ["creating IAM Role"], ["CreateRole", "EntityAlreadyExists", "HTTP 409"]),
    ("aws", f"Error: reading Lambda Function (MyCompanyReceiver): operation error Lambda: GetFunction, https response error StatusCode: 403, RequestID: 0a1b-2c3d, api error\n│ AccessDeniedException: User: arn:aws:sts::{ACCOUNT}:assumed-role/ContosoRole/GitHubActions is not authorized",
     ["reading Lambda Function"], ["GetFunction", "AccessDeniedException", "HTTP 403"]),
    ("aws", f"Error: AccessDenied: User arn:aws:iam::{ACCOUNT}:user/JaneDoe is not authorized", ["AccessDenied"], []),
    ("aws", f"An error occurred (ResourceNotFoundException) when calling the GetFunction operation: Function not found: arn:aws:lambda:eu-west-2:{ACCOUNT}:function:ContosoThing",
     [], ["ResourceNotFoundException"]),
    ("azure", f'Error: checking for presence of existing Container App (Subscription: "{SUBSCRIPTION}"\nContainer App Name: "ContosoApp"): GET https://management.azure.com/subscriptions/{SUBSCRIPTION}/resourceGroups/ContosoGroup\nRESPONSE 409: 409 Conflict\nERROR CODE: ContainerAppOperationInProgress\n',
     ["checking for presence of existing Container App"], ["ContainerAppOperationInProgress", "HTTP 409"]),
    ("azure", f'Error: creating Resource Group "ContosoGroup": resources.GroupsClient#CreateOrUpdate: Code="AuthorizationFailed" Message="The client \'{SUBSCRIPTION}\' of ContosoTenant"',
     ["creating Resource Group"], ["AuthorizationFailed"]),
    ("azure", "Error: performing CreateOrUpdate: unexpected status 403 (403 Forbidden) with error: LinkedAuthorizationFailed: The client of ContosoTenant",
     ["performing CreateOrUpdate"], ["LinkedAuthorizationFailed"]),
    ("azure", "Error: failed to lock azure state: unexpected status 403 AuthorizationPermissionMismatch in ContosoStorage",
     ["failed to lock azure state"], ["AuthorizationPermissionMismatch"]),
    ("gcp", "Error: Error creating Service: googleapi: Error 403: Permission 'run.services.create' denied on resource 'projects/contoso-prod/locations/europe-west2'.\n Details: \"reason\": \"IAM_PERMISSION_DENIED\", CONTOSO_PROD_SA",
     ["Error creating Service"], ["IAM_PERMISSION_DENIED", "HTTP 403"]),
    ("gcp", "Error: Error when enabling: googleapi: Error 400: FAILED_PRECONDITION code=400 CONTOSO_PROD_SA",
     ["Error when enabling"], ["FAILED_PRECONDITION", "HTTP 400"]),
    # Only the site's upload client says "Reason:".
    ("", "Reason: The subscription of Contoso Production is disabled", [], []),
]
# The differences that are needed, each held by a test of the site's own.
NEEDED = {
    # Its upload client says why after "Reason:", in up to twelve words.
    ("site", "Reason: The subscription of Contoso Production is disabled"): ["The subscription of Contoso Production is disabled"],
    ("site", "Reason: No matching Static Web App was found or the api key was invalid."): ["No matching Static Web App was found or the api key was"],
    # It has the only S3 bucket whose errors are shown here.
    ("site", "Error: creating S3 Bucket (ContosoBucket)"): ["creating S3 Bucket"],
}


class Harmless(unittest.TestCase):
    def test_these_are_all_the_copies(self):
        self.assertEqual(set(copies()), set(COPIES))

    def test_none_says_more_than_the_others(self):
        for name, node in copies().items():
            for cloud, error, words, codes in ERRORS:
                with self.subTest(copy=name, error=error[:80]):
                    said_here = said(node, error)
                    if (name, error) in NEEDED:
                        self.assertEqual(said_here, NEEDED[name, error])
                    elif cloud in COPIES[name]:
                        self.assertEqual(said_here, words + ([", ".join(codes)] if codes else []))
                    else:
                        # Another cloud's codes may stay unsaid, and nothing else may be said.
                        self.assertEqual(said_here[:len(words)], words)
                        for line in said_here[len(words):]:
                            self.assertLessEqual(set(line.split(", ")), set(codes))

    def test_what_only_the_site_needs(self):
        for name, node in copies().items():
            for error in ("Reason: No matching Static Web App was found or the api key was invalid.", "Error: creating S3 Bucket (ContosoBucket)"):
                with self.subTest(copy=name, error=error):
                    plain = ["creating S"] if error.startswith("Error") else []
                    self.assertEqual(said(node, error), NEEDED.get((name, error), plain))

    def test_no_copy_says_longer_or_more_lines(self):
        error = "".join(f"Error: {' '.join([letter * 20] * 10)}: detail\n" for letter in "abcde")
        for name, node in copies().items():
            with self.subTest(copy=name):
                self.assertEqual([len(line) for line in said(node, error)], [160] * 4)

    def test_the_copies_end_alike(self):
        """How many lines and codes, and how long. dns has no codes."""
        ends = {name: ast.dump(node.body[-1]) for name, node in copies().items() if name != "dns"}
        for name, end in ends.items():
            with self.subTest(copy=name):
                self.assertEqual(end, ends["live"])

    def test_the_site_reads_as_the_others_do(self):
        found = copies()
        words = pattern(found["dns"], "words").replace("[A-Za-z][A-Za-z'-]*", "(?:S3|[A-Za-z][A-Za-z'-]*)")
        self.assertEqual(pattern(found["site"], "found").split("|Reason: ")[0], words)
        for name in ("live", "live-aws"):
            with self.subTest(copy=name):
                anchor = pattern(found[name], "codes").removesuffix(CODE)
                self.assertNotEqual(anchor, pattern(found[name], "codes"))
                self.assertIn(anchor, pattern(found["site"], "codes"))

    def test_the_words_are_found_alike(self):
        """An error of a form that no line above has: a rule that only one copy gets for its words shows here."""
        found = {name: [ast.dump(one) for one in node.body if isinstance(one, ast.Assign) and one.targets[0].id in ("text", "words")]
                 for name, node in copies().items() if name != "site"}
        for name, statements in found.items():
            with self.subTest(copy=name):
                self.assertEqual(statements, found["dns"])


if __name__ == "__main__":
    unittest.main()
