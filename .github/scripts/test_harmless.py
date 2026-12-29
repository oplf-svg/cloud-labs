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
# What the copies are allowed to differ in: the words one error line has, and where AWS and Azure put a code.
WORDS = r"""Error: ((?:[A-Za-z][A-Za-z'-]*,? ?){1,10})"""
AZURE = r'''(?:(?<![A-Za-z])(?:Code[=:] ?|"code": ?)"|ERROR CODE: |with error: |unexpected status [0-9]{3} )'''
AWS = r"(?:api error |error occurred \(|operation error [A-Za-z0-9 ]{1,40}: |(?:RequestID|HostID): [^\s,]+, )"
STATUSES = 'status = "CANCELLED|UNKNOWN|INVALID_ARGUMENT|DEADLINE_EXCEEDED|NOT_FOUND|ALREADY_EXISTS|PERMISSION_DENIED|UNAUTHENTICATED|RESOURCE_EXHAUSTED|FAILED_PRECONDITION|ABORTED|OUT_OF_RANGE|UNIMPLEMENTED|INTERNAL|UNAVAILABLE|DATA_LOSS"'
GOOGLE = r'''codes = dict.fromkeys(one or other for one, other in re.findall(rf'"reason": ?"([A-Z][A-Z_]{{5,40}})"|\b({status})\b', flat))'''


def sources():
    found = {}
    for path in sorted(ROOT.glob("*/deploy/*.py")):
        source = path.read_text(encoding="utf-8")
        for node in ast.parse(source).body:
            if isinstance(node, ast.FunctionDef) and node.name == "harmless":
                found[path.parts[-3]] = ast.get_source_segment(source, node)
    return found


def copies():
    return {name: ast.parse(source).body[0] for name, source in sources().items()}


def changed(statement, old, new):
    assert old in statement, f"live no longer has {old!r}: change it here, and see that every copy follows"
    return statement.replace(old, new)


def behind(found):
    """The copies that are not live's, statement for statement, but for the differences named here."""
    node = ast.parse(found["live"]).body[0]
    live = [ast.get_source_segment(found["live"], one) for one in node.body[1:]]
    if len(live) != 6:
        return ["live"]
    text, words, flat, codes, http, end = live
    assert WORDS in words, f"live no longer has {WORDS!r}: change it here, and see that every copy follows"
    site_words = changed(WORDS, "[A-Za-z][A-Za-z'-]*", "(?:S3|[A-Za-z][A-Za-z'-]*)")
    reason = changed(changed(WORDS, "Error: ", "Reason: "), "{1,10}", "{1,12}")
    expected = {
        # No codes.
        "dns": [text, words, "return [line[:160] for line in list(words)[:4]]"],
        "live": live,
        "live-aws": [text, words, flat, changed(codes, AZURE, AWS), http, end],
        # Google's codes and statuses.
        "live-gcp": [text, words, flat, STATUSES, GOOGLE, changed(http, "StatusCode[:=] ?|RESPONSE ", "Error |code[:=] ?"), end],
        # Its upload client's "Reason:", S3, both clouds' codes, and only the one spelling of StatusCode.
        "site": [text,
                 f'''found = re.findall(r"{site_words}|{reason}", text)''',
                 '''words = dict.fromkeys((error or reason).strip(" ,") for error, reason in found)''',
                 flat, changed(codes, AZURE, f"(?:{AWS}|{AZURE})"), changed(http, "StatusCode[:=] ?", "StatusCode: "), end],
    }
    names = []
    for name, source in found.items():
        function = ast.parse(source).body[0]
        same = [ast.dump(ast.parse(one).body[0]) for one in expected.get(name, [])]
        if [ast.dump(one) for one in function.body[1:]] != same or ast.dump(function.args) != ast.dump(node.args):
            names.append(name)
    return names


def said(node, error):
    names = {"re": re}
    exec(compile(ast.Module([node], []), "harmless", "exec"), names)
    return names["harmless"](error)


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

    def test_the_copies_are_alike(self):
        """Every statement after the docstring, so a new rule, a loop or a `|=` that only one copy gets shows here."""
        self.assertEqual(behind(sources()), [])

    def test_a_copy_that_falls_behind_is_seen(self):
        found = sources()
        flat, end = "    flat = re.sub", "    return [line"
        more = '    words |= dict.fromkeys(re.findall(r"record ([a-z]+)", text))\n'
        for name, old, new in (
                ("site", "    found = ", '    text = re.sub(r"zone [^\\n]*", "zone", text)\n    found = '),
                ("dns", end, '    for one in [w for w in words if w.startswith("zone ")]:\n        del words[one]\n' + end),
                ("dns", end, more + end),
                ("live", flat, more + flat),
                ("live", "([1-5][0-9]{2})", "([0-9a-f-]{3,40})"),
                ("live-gcp", "[A-Z_]{{5,40}}", "[A-Za-z_]{{5,40}}"),
                ("site", "{1,10})", "{1,11})")):
            with self.subTest(copy=name, new=new):
                self.assertIn(old, found[name])
                self.assertNotEqual(behind(found | {name: found[name].replace(old, new, 1)}), [])


if __name__ == "__main__":
    unittest.main()
