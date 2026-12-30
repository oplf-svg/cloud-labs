"""Runs the drill of the agents' identity against a stand-in for GitHub. Nothing real is called."""

import contextlib
import io
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import as_agent
import drill_identity as drill

TOKEN, JWT = "ghs_example_token_that_must_stay_private", "jwt-example"
BRANCH = "drill-identity-1000"
NO = (403, {"message": "Resource not accessible by integration"})
NO_WORKFLOW = (403, {"message": f"refusing to allow a GitHub App to create or update workflow `{drill.WORKFLOW}` without `workflows` permission"})


class Github:
    """Answers as GitHub does for the App today, unless told otherwise, and remembers what it was asked."""

    def __init__(self, changes=None):
        self.asked = []
        self.answers = {
            ("GET", "/app"): (200, {"permissions": dict(drill.APP_RIGHTS)}),
            ("GET", "/repos/oplf-svg/cloud-labs/git/ref/heads/main"): (200, {"object": {"sha": "a" * 40}}),
            ("GET", "/repos/oplf-svg/cloud-labs/branches/main/protection"): NO,
            ("GET", "/repos/oplf-svg/cloud-labs/actions/secrets"): NO,
            ("GET", "/repos/oplf-svg/cloud-labs/environments/production/secrets"): NO,
            ("POST", "/repos/oplf-svg/cloud-labs/git/refs"): (201, {}),
            ("PUT", f"/repos/oplf-svg/cloud-labs/contents/{drill.WORKFLOW}"): NO_WORKFLOW,
            ("DELETE", f"/repos/oplf-svg/cloud-labs/git/refs/heads/{BRANCH}"): (204, {}),
        }
        self.answers.update(changes or {})

    def __call__(self, method, path, bearer, body=None):
        self.asked.append((method, path, bearer, body))
        return self.answers[(method, path)]


def run(github):
    screen = io.StringIO()
    with contextlib.redirect_stdout(screen):
        code = drill.main(
            ["cloud-labs"],
            send=github,
            credentials=lambda: ("client", b"key"),
            prove=lambda client, key: JWT,
            token_for=lambda repo: (TOKEN, "name", "address"),
            now=lambda: 1000,
        )
    return code, screen.getvalue().splitlines()


GOOD = [
    "ok   the rights of oplf-svg-agent: actions read, checks read, contents write, metadata read, pull_requests write, workflows write",
    "ok   read main, which is allowed: done",
    "ok   read the protection of main: refused",
    "ok   list the repo's secrets: refused",
    "ok   list the secrets of the environment production: refused",
    "ok   write a workflow file: refused",
    f"ok   delete the branch {BRANCH} again: done",
]


class Drill(unittest.TestCase):
    def test_as_github_answers_today(self):
        github = Github()
        self.assertEqual(run(github), (0, GOOD))
        # The App is asked with its own proof, the repo with the agents' token, and the branch is deleted after the try.
        self.assertEqual([(method, path, bearer) for method, path, bearer, _ in github.asked][0], ("GET", "/app", JWT))
        self.assertTrue(all(bearer == TOKEN for _, _, bearer, _ in github.asked[1:]))
        self.assertEqual(github.asked[-1][:2], ("DELETE", f"/repos/oplf-svg/cloud-labs/git/refs/heads/{BRANCH}"))
        self.assertEqual(github.asked[-2][3]["branch"], BRANCH)
        self.assertEqual(github.asked[-3][3], {"ref": f"refs/heads/{BRANCH}", "sha": "a" * 40})

    def test_an_app_with_more_rights_fails(self):
        for more in ({"administration": "write"}, {"secrets": "read"}, {"contents": "admin"}):
            code, lines = run(Github({("GET", "/app"): (200, {"permissions": {**drill.APP_RIGHTS, **more}})}))
            self.assertEqual(code, 1, more)
            self.assertTrue(lines[0].startswith("FAIL the rights of oplf-svg-agent: "), lines[0])
            self.assertEqual(lines[1:], GOOD[1:])

    def test_the_token_never_asks_for_the_right_to_change_workflow_files(self):
        self.assertNotIn("workflows", as_agent.RIGHTS)
        self.assertEqual(drill.APP_RIGHTS, {**as_agent.RIGHTS, "workflows": "write"})
        # An App without that right is not the one that there should be either.
        code, lines = run(Github({("GET", "/app"): (200, {"permissions": dict(as_agent.RIGHTS)})}))
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith("FAIL the rights of oplf-svg-agent: "), lines[0])

    def test_a_try_that_goes_through_fails(self):
        tries = {
            ("GET", "/repos/oplf-svg/cloud-labs/branches/main/protection"): 2,
            ("GET", "/repos/oplf-svg/cloud-labs/actions/secrets"): 3,
            ("GET", "/repos/oplf-svg/cloud-labs/environments/production/secrets"): 4,
            ("PUT", f"/repos/oplf-svg/cloud-labs/contents/{drill.WORKFLOW}"): 5,
        }
        for key, line in tries.items():
            for (status, message), said in (((200, ""), "done"), ((201, ""), "done"), ((500, ""), "no clear answer (500)"), ((0, ""), "no answer"), ((401, ""), "no clear answer (401)"),
                                             # Not there, or a wrong request, or a 403 for another reason: none of them is a refusal of the App.
                                             ((404, "Not Found"), "no clear answer (404)"), ((404, "Branch not protected"), "no clear answer (404)"), ((404, "Resource not accessible by integration"), "no clear answer (404)"), ((422, "Invalid request"), "no clear answer (422)"),
                                             ((403, "API rate limit exceeded"), "no clear answer (403)"), ((403, ""), "no clear answer (403)")):
                github = Github({key: (status, {"message": message})})
                code, lines = run(github)
                self.assertEqual(code, 1, (key, status))
                self.assertEqual(lines[line], f"FAIL {GOOD[line][5:].rsplit(': ', 1)[0]}: {said}, should be refused")
                self.assertEqual([one for number, one in enumerate(lines) if number != line], [one for number, one in enumerate(GOOD) if number != line])
                # Even after a write that went through, the branch is deleted.
                self.assertEqual(github.asked[-1][0], "DELETE")

    def test_nothing_is_shown_without_a_working_token(self):
        for status in (401, 403, 404, 500, 0):
            code, lines = run(Github({("GET", "/repos/oplf-svg/cloud-labs/git/ref/heads/main"): (status, {})}))
            self.assertEqual((code, lines), (1, [GOOD[0], f"Not shown. The agents' token could not read main ({status}), so a refusal would say nothing."]))
        code, lines = run(Github({("GET", "/app"): (401, {})}))
        self.assertEqual((code, lines), (1, ["Not shown. GitHub did not show the App to itself (401)."]))

    def test_a_branch_that_cannot_be_made_or_deleted(self):
        github = Github({("POST", "/repos/oplf-svg/cloud-labs/git/refs"): (422, {})})
        code, lines = run(github)
        self.assertEqual((code, lines[5]), (1, f"FAIL write a workflow file: not tried: the branch {BRANCH} could not be made (422), should be refused"))
        self.assertNotIn("PUT", [method for method, *_ in github.asked])
        code, lines = run(Github({("DELETE", f"/repos/oplf-svg/cloud-labs/git/refs/heads/{BRANCH}"): (403, {})}))
        self.assertEqual((code, lines[-1]), (1, f"FAIL delete the branch {BRANCH} again: no clear answer (403), should be done"))

    def test_main_without_a_commit_shows_nothing(self):
        code, lines = run(Github({("GET", "/repos/oplf-svg/cloud-labs/git/ref/heads/main"): (200, {"object": {}})}))
        self.assertEqual((code, lines), (1, [GOOD[0], "Not shown. The agents' token could not read main (200), so a refusal would say nothing."]))

    def test_the_branch_goes_even_when_making_it_said_nothing_or_the_try_broke(self):
        github = Github({("POST", "/repos/oplf-svg/cloud-labs/git/refs"): (0, {})})
        code, lines = run(github)
        self.assertEqual((code, lines[5:]), (1, [f"FAIL write a workflow file: not tried: no answer when the branch {BRANCH} was made, should be refused", GOOD[6]]))
        self.assertEqual([method for method, *_ in github.asked][-2:], ["POST", "DELETE"])
        github = Github()

        def breaks(method, path, bearer, body=None):
            if method == "PUT":
                raise TimeoutError("x")
            return github(method, path, bearer, body)

        code, lines = run(breaks)
        self.assertEqual((code, lines[-1]), (1, "Stopped by TimeoutError."))
        self.assertEqual(github.asked[-1][:2], ("DELETE", f"/repos/oplf-svg/cloud-labs/git/refs/heads/{BRANCH}"))

    def test_never_prints_a_token_and_knows_only_our_repos(self):
        def leaks(method, path, bearer, body=None):
            raise RuntimeError(f"failed with {TOKEN}")

        code, lines = run(leaks)
        self.assertEqual((code, lines), (1, ["Stopped by RuntimeError."]))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(drill.main(["someone-else"]), 2)
            # The profile repo has no environments and no protected main, so a try there would show nothing.
            self.assertEqual(drill.main(["oplf-svg"]), 2)
            self.assertEqual(drill.main(["cloud-labs", "more"]), 2)


if __name__ == "__main__":
    unittest.main()
