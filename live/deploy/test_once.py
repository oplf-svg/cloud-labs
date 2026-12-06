"""once.py against a pretended psql, and its query against a real PostgreSQL of its own where there is one (GitHub's Ubuntu
runners have one installed and stopped; under CI its absence is red, on a Mac without one the test is skipped)."""

import glob
import io
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import deploy
import once
import test_deploy

ENV = {"PATH": "/usr/bin:/bin"}
SERVER = "psql-live-0a1b2c3d"


class Psql:
    """deploy.call for psql alone: it keeps what it was asked and answers as told."""

    def __init__(self, stdout="0|0|0\n", code=0, stderr=""):
        self.stdout, self.code, self.stderr, self.asked = stdout, code, stderr, []

    def __call__(self, run, command, env, **options):
        self.asked.append((command, env))
        return subprocess.CompletedProcess(command, self.code, self.stdout, self.stderr)


def checked(server=SERVER, psql=None):
    psql = psql or Psql()
    out = io.StringIO()
    with redirect_stdout(out):
        try:
            once.check(server, "entra-token", ENV, None, psql)
        except once.Broken as problem:
            return out.getvalue(), str(problem), psql
    return out.getvalue(), None, psql


class Once(unittest.TestCase):
    def test_each_delivery_counted_once_is_green(self):
        out, broken, _ = checked(psql=Psql("3|3|0\n"))
        self.assertIsNone(broken)
        self.assertEqual(out, "once: runs checked 3, seen==stored 3, mismatches 0\n")

    def test_a_mismatch_is_red(self):
        out, broken, _ = checked(psql=Psql("3|2|1\n"))
        self.assertEqual(broken, "once does not hold: runs checked 3, seen==stored 2, mismatches 1.")
        self.assertIn("mismatches 1", out)

    def test_no_database_yet_is_nothing_to_check(self):
        out, broken, psql = checked(server=None)
        self.assertIsNone(broken)
        self.assertIn("no database yet", out)
        self.assertEqual(psql.asked, [])

    def test_a_database_that_cannot_be_asked_is_red_and_says_nothing_of_it(self):
        out, broken, _ = checked(psql=Psql("", 2, f'psql: error: connection to server at "{SERVER}.postgres.database.azure.com" failed: role "live-look"'))
        self.assertEqual(broken, "once could not be read: psql stopped with 2.")
        self.assertNotIn(SERVER, out + broken)

    def test_an_answer_that_is_not_three_numbers_is_red(self):
        for answer in ("", "1|1\n", "a|b|c\n", "1|1|0\n2|2|0\n"):
            with self.subTest(answer=answer):
                self.assertIsNotNone(checked(psql=Psql(answer))[1])

    def test_it_signs_in_with_the_token_as_the_look_role_and_checks_the_server(self):
        _, _, psql = checked()
        ((command, env),) = psql.asked
        self.assertEqual(command[command.index("--username") + 1], "live-look")
        self.assertEqual(command[command.index("--host") + 1], f"{SERVER}.postgres.database.azure.com")
        self.assertEqual(command[command.index("--dbname") + 1], "platform")
        self.assertEqual((env["PGPASSWORD"], env["PGSSLMODE"], env["PGSSLROOTCERT"]), ("entra-token", "verify-full", "system"))
        self.assertIn("--no-psqlrc", command)

    def test_the_query_only_reads(self):
        words = once.QUERY.lower().split()
        self.assertEqual(words[0], "with")
        for word in ("insert", "update", "delete", "truncate", "drop", "alter", "grant", "create"):
            self.assertNotIn(word, words)


class Morning(unittest.TestCase):
    """The look that the clock starts says once, and is red when it does not hold."""

    def look(self, psql):
        world = World()
        out = io.StringIO()
        with tempfile.NamedTemporaryFile("r") as output, redirect_stdout(out), \
                mock.patch.object(deploy, "prepare", lambda *a, **k: (Azure(), None, {"resource_changes": []}, "f" * 64)), \
                mock.patch.object(deploy, "firewall_state", lambda azure: "fits"), \
                mock.patch.object(deploy, "check_image", lambda *a: None), \
                mock.patch.object(deploy, "call", psql):
            env = test_deploy.ENV | {"GITHUB_EVENT_NAME": "schedule", "GITHUB_OUTPUT": output.name}
            code = deploy.main(["look"], env=env, send=world.send, fetch=lambda path: None)
        return code, out.getvalue(), world

    def test_green_says_the_numbers_and_signs_in_for_the_database(self):
        code, out, world = self.look(Psql("2|2|0\n"))
        self.assertEqual(code, 0, out)
        self.assertIn("once: runs checked 2, seen==stored 2, mismatches 0", out)
        self.assertIn("scope=https%3A%2F%2Fossrdbms-aad.database.windows.net%2F.default", " ".join(world.forms))

    def test_once_broken_is_red(self):
        code, out, _ = self.look(Psql("2|1|1\n"))
        self.assertEqual(code, 1)
        self.assertIn("Stopped. once does not hold: runs checked 2, seen==stored 1, mismatches 1.", out)


class World:
    """GitHub's token and Entra's: what was asked for, kept."""

    def __init__(self):
        self.forms = []

    def send(self, method, url, headers=None, body=None):
        import base64
        if "example.invalid/token" in url:
            part = base64.urlsafe_b64encode(json.dumps({"sub": deploy.SUBJECTS["cloud-labs"]["plan"]}).encode()).decode().rstrip("=")
            return 200, {}, json.dumps({"value": f"e30.{part}.c2ln"}).encode()
        if "login.microsoftonline.com" in url:
            self.forms.append(body.decode())
            return 200, {}, json.dumps({"access_token": "key"}).encode()
        return 500, {}, b""


class Azure:
    def server(self):
        return SERVER


# The two tables as webhook-platform's db/001_inbox.sql and db/003_runs.sql make them, only the columns that the query reads and
# those that a row needs.
TABLES = """
create table inbox (feed text not null, event_id text not null, body bytea not null, state text not null, primary key (feed, event_id));
create table runs (repository text not null, run_id bigint not null, seen bigint not null default 1, primary key (repository, run_id));
"""


def body(repository, run=None):
    value = {"repository": {"full_name": repository}} | ({"workflow_run": {"id": run}} if run else {"zen": "z", "hook_id": 1})
    return "'\\x" + json.dumps(value).encode().hex() + "'::bytea"


def installed():
    """initdb of an installed PostgreSQL, the newest, or None."""
    found = sorted(glob.glob("/usr/lib/postgresql/*/bin/initdb"), key=lambda path: int(path.split("/")[4]))
    return found[-1] if found else shutil.which("initdb")


@unittest.skipIf(not installed() and not os.environ.get("CI"), "no PostgreSQL here; CI has one")
class Query(unittest.TestCase):
    """The query itself, in a PostgreSQL of its own that lives as long as the test."""

    @classmethod
    def setUpClass(cls):
        initdb = installed()
        if initdb is None:
            raise AssertionError("CI has no PostgreSQL, so the query was not tried.")
        bin = pathlib.Path(initdb).parent
        cls.folder = tempfile.mkdtemp()
        data, cls.socket = pathlib.Path(cls.folder) / "data", pathlib.Path(cls.folder)
        subprocess.run([str(bin / "initdb"), "-D", str(data), "-U", "once", "--auth=trust", "-E", "UTF8"], check=True, capture_output=True)
        subprocess.run([str(bin / "pg_ctl"), "-D", str(data), "-l", str(cls.socket / "log"), "-w", "-o", f"-k {cls.socket} -c listen_addresses=''", "start"],
                       check=True, capture_output=True)
        cls.bin, cls.data = bin, data

    @classmethod
    def tearDownClass(cls):
        subprocess.run([str(cls.bin / "pg_ctl"), "-D", str(cls.data), "-m", "immediate", "stop"], capture_output=True)
        shutil.rmtree(cls.folder, ignore_errors=True)

    def ask(self, rows):
        psql = [str(self.bin / "psql"), "--no-psqlrc", "--no-align", "--tuples-only", "--set", "ON_ERROR_STOP=1", "--host", str(self.socket),
                "--username", "once", "--dbname", "postgres"]
        subprocess.run(psql + ["--command", "drop table if exists inbox, runs;" + TABLES + rows], check=True, capture_output=True)
        done = subprocess.run(psql + ["--command", once.QUERY], check=True, capture_output=True, text=True)
        return once.numbers(done.stdout)

    def inbox(self, number, body_sql, state="done", feed="github-cloud-labs"):
        return f"insert into inbox values ('{feed}', '{number:064x}', {body_sql}, '{state}');"

    def test_each_done_delivery_counted_once(self):
        rows = "".join([
            self.inbox(1, body("oplf-svg/cloud-labs", 41)), self.inbox(2, body("oplf-svg/cloud-labs", 41)), self.inbox(3, body("oplf-svg/cloud-labs", 42)),
            # Not applied (yet), a ping, and another feed's: none of them counts.
            self.inbox(4, body("oplf-svg/cloud-labs", 42), state="waiting"), self.inbox(5, body("oplf-svg/cloud-labs", 42), state="aside"),
            self.inbox(6, body("oplf-svg/cloud-labs")), self.inbox(7, body("oplf-svg/cloud-labs", 41), feed="shop-a"),
            "insert into runs values ('oplf-svg/cloud-labs', 41, 2), ('oplf-svg/cloud-labs', 42, 1);",
        ])
        self.assertEqual(self.ask(rows), (2, 2, 0))

    def test_a_delivery_worked_on_twice(self):
        rows = self.inbox(1, body("oplf-svg/cloud-labs", 41)) + "insert into runs values ('oplf-svg/cloud-labs', 41, 2);"
        self.assertEqual(self.ask(rows), (1, 0, 1))

    def test_a_done_delivery_that_was_not_counted(self):
        rows = self.inbox(1, body("oplf-svg/cloud-labs", 41)) + self.inbox(2, body("oplf-svg/cloud-labs", 41)) + "insert into runs values ('oplf-svg/cloud-labs', 41, 1);"
        self.assertEqual(self.ask(rows), (1, 0, 1))

    def test_a_delivery_about_a_run_that_is_not_there(self):
        self.assertEqual(self.ask(self.inbox(1, body("oplf-svg/cloud-labs", 41))), (0, 0, 1))

    def test_the_same_run_number_in_another_repository_is_another_run(self):
        rows = self.inbox(1, body("oplf-svg/cloud-labs", 41)) + "insert into runs values ('oplf-svg/cloud-labs', 41, 1), ('oplf-svg/other', 41, 1);"
        self.assertEqual(self.ask(rows), (2, 1, 1))

    def test_nothing_at_all(self):
        self.assertEqual(self.ask(""), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
