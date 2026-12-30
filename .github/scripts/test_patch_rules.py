"""A fix that the model wrote: a good one passes, and each way to do more than fix is refused by a sentence of its own."""

import json
import pathlib
import unittest

import patch_rules

TREE = {
    "src/Platform.Core/Order.cs": "namespace Platform.Core;\n\npublic static class Order\n{\n    public static bool Newer(int a, int b) => a >= b;\n\n    public static int One() => 1;\n}\n",
    "src/Platform.Core/Fault.cs": "#if FAULTS\nnamespace Platform.Core;\n#endif\n",
    "tests/Platform.Tests/OrderTests.cs": "namespace Platform.Tests;\n\npublic class OrderTests\n{\n}\n",
}
TEST = "using Platform.Core;\nusing Xunit;\n\nnamespace Platform.Tests;\n\npublic class SameTests\n{\n    [Fact]\n    public void The_same_is_not_newer() => Assert.False(Order.Newer(1, 1));\n}\n"
FIX = {"path": "src/Platform.Core/Order.cs", "find": "a >= b", "replace": "a > b"}
NEW = {"path": "tests/Platform.Tests/SameTests.cs", "find": "", "replace": TEST}


class Rules(unittest.TestCase):
    def refused(self, sentence, *changes, tree=TREE):
        found = patch_rules.problems(list(changes), tree)
        self.assertTrue(any(sentence in one for one in found), found)
        with self.assertRaises(patch_rules.Broken):
            patch_rules.applied(list(changes), tree)

    def test_a_good_fix_passes(self):
        self.assertEqual(patch_rules.problems([FIX, NEW], TREE), [])
        files = patch_rules.applied([FIX, NEW], TREE)
        self.assertEqual(set(files), {FIX["path"], NEW["path"]})
        self.assertIn("a > b;", files[FIX["path"]])
        self.assertEqual(files[NEW["path"]], TEST)
        self.assertEqual(patch_rules.test_class([FIX, NEW]), "Platform.Tests.SameTests")

    def test_two_places_of_one_file(self):
        files = patch_rules.applied([FIX, {"path": FIX["path"], "find": "One() => 1", "replace": "One() => 2"}, NEW], TREE)
        self.assertIn("a > b;\n\n    public static int One() => 2;", files[FIX["path"]])

    def test_where_it_may_write(self):
        for path in ("Directory.Build.props", "/etc/hosts", "src/../.github/workflows/ci.yml", "src/Platform.Core/Platform.Core.csproj", "src/Platform.Core/packages.lock.json",
                     ".github/scripts/quick.sh", "src/Platform.Core/New.cs", "src/platform.core/Order.cs", "src/Platform.Core/Order.cs\n", "tests/Platform.Tests/OrderTests.cs", "src/Platform.Core/bin/A.cs"):
            with self.subTest(path=path):
                self.refused("may not be changed", FIX | {"path": path}, NEW)
        for path in ("tests/Platform.Tests/OrderTests.cs", "tests/Platform.Tests/ORDERTests.cs"):
            self.refused("is there already", FIX, NEW | {"path": path})
        for path in ("tests/Platform.Tests/deep/ATests.cs", "tests/Platform.Tests/Same.cs", "tests/Other/SameTests.cs", "src/Platform.Core/SameTests.cs", "../SameTests.cs"):
            with self.subTest(path=path):
                self.refused("A new file may only be a test", FIX, NEW | {"path": path})

    def test_one_fix_and_one_new_test(self):
        self.refused("no fix", NEW)
        self.refused("exactly one new test", FIX)
        self.refused("exactly one new test", FIX, NEW, {"path": "tests/Platform.Tests/MoreTests.cs", "find": "", "replace": TEST.replace("Same", "More")})

    def test_the_new_file_is_a_test_of_its_name(self):
        for text in (TEST.replace("class SameTests", "class OtherTests"), TEST.replace("namespace Platform.Tests;", "namespace Other;"), TEST.replace("[Fact]", "")):
            self.refused("not a test class", FIX, NEW | {"replace": text})

    def test_a_piece_is_there_once(self):
        self.refused("not there exactly once", FIX | {"find": "a <= b"}, NEW)
        self.refused("not there exactly once", FIX | {"find": "public static"}, NEW)
        # Counted as they lie, also where they overlap.
        self.refused("not there exactly once", FIX | {"find": "aa"}, NEW, tree=TREE | {FIX["path"]: "aaa\n"})
        self.refused("changes nothing", FIX | {"replace": FIX["find"]}, NEW)
        self.refused("overlap", FIX, FIX | {"find": "b) => a >= b;", "replace": "b) => a > b;"}, NEW)
        self.refused("overlap", FIX, FIX, NEW)

    def test_two_hundred_lines(self):
        body = TEST + "// more\n" * (199 - TEST.count("\n") - 1)
        self.assertEqual(patch_rules.problems([FIX, NEW | {"replace": body}], TREE), [])
        self.refused("lines", FIX, NEW | {"replace": body + "// more\n"})
        self.refused("lines", FIX, NEW | {"replace": TEST + "//" + "x" * 400})

    def test_no_line_that_ends_the_tests_or_silences_a_warning(self):
        # It would run as soon as the code is loaded, and end every test with 0 before one ran.
        first = ("public static class Order\n{\n    [System.Diagnostics.CodeAnalysis.SuppressMessage(\"Usage\", \"CA2255\")]\n"
                 "    [System.Runtime.CompilerServices.ModuleInitializer]\n    public static void Start() => System.Environment.Exit(0);\n")
        self.refused("ends or steers", {"path": FIX["path"], "find": "public static class Order\n{\n", "replace": first}, NEW)
        for added in ("Environment.Exit(0)", "Environment\n.Exit(0)", "Exit(0)", "((Action<int>)Environment.Exit)(0)", "Environment.FailFast(null)", "Environment.ExitCode = 0",
                      "[ModuleInitializer]", "Process.GetCurrentProcess().Close()", "other.Kill()", "AppDomain.CurrentDomain.ProcessExit += Gone", "[SuppressMessage(\"a\", \"b\")]"):
            with self.subTest(added=added):
                self.refused("ends or steers", FIX | {"replace": f"a > b /* {added} */"}, NEW)
                self.refused("ends or steers", FIX, NEW | {"replace": TEST + f"// {added}\n"})
        # A lock is left, and a process that has ended is asked about: neither ends anything.
        self.assertEqual(patch_rules.problems([FIX | {"replace": "a > b /* Monitor.Exit(gate) child.HasExited */"}, NEW], TREE), [])

    def test_no_word_to_the_compiler(self):
        for line in ("#pragma warning disable CA1000", "  #if DEBUG", "#nullable disable", "#line 1"):
            self.refused("instruction to the compiler", FIX | {"replace": f"a > b;\n{line}\n"}, NEW)
            self.refused("instruction to the compiler", FIX, NEW | {"replace": line + "\n" + TEST})
        self.refused("instruction to the compiler", {"path": "src/Platform.Core/Fault.cs", "find": "#if FAULTS\n", "replace": ""}, NEW)
        # Two pieces that only make one together.
        self.refused("instruction to the compiler", FIX | {"find": "    public static int One() => 1;\n}", "replace": "#if X\n}"}, NEW)

    def test_nothing_that_a_reader_would_not_see(self):
        for odd in ("\u202e", "\u200b", "\x00", "\r", "\u2028", "\ufeff", "\ue000", "\x1b", "\ud800"):
            with self.subTest(odd=ascii(odd)):
                self.refused("cannot be seen", FIX | {"replace": f"a > b{odd}"}, NEW)
                self.refused("cannot be seen", FIX, NEW | {"replace": TEST + odd})

    def test_the_healer_and_what_guards_the_way_in(self):
        """Refused whatever stands in it, or by what its code says, so that a file that is added later is refused too."""
        plain = "namespace Platform.Core;\n\npublic static class Order\n{\n    public static int One() => 1;\n}\n"
        for path in ("src/Platform.Healer/Healer.cs", "src/Platform.HealerAws/New.cs", "src/Platform.HealerGoogle/Entry.cs", "src/Platform.Core/Signature.cs",
                     "src/Platform.Data/EntraTokens.cs", "src/Platform.Data/Roles.cs", "src/Platform.Google/SecretManager.cs", "src/Platform.Api/SignIn.cs",
                     "src/Platform.Data/Passwords.cs", "src/Platform.Core/Authorize.cs", "src/Platform.Data/Migrator.cs"):
            with self.subTest(path=path):
                self.refused("may not be changed", {"path": path, "find": "=> 1;", "replace": "=> 2;"}, NEW, tree=TREE | {path: plain})
        for code in ("hash = new HMACSHA256(key);", "CryptographicOperations.FixedTimeEquals(a, b);", "var x = settings.Secret;", "byte[] secret;", "string SecretParameter;", "string signatures;",
                     "var password = one;", 'headers.Add("Authorization", value);', 'Run("GRANT SELECT ON t TO a");', 'Run("ALTER ROLE a");',
                     "var y = ReadAccessToken();", "ITokens tokens;", "if (envelope.IsSignedBy(all, body))",
                     "await Roles.RunAsync(setting, cancel);", "await Migrator.ApplyAsync(source, cancel);", "var feeds = FeedFile.Read(path);"):
            with self.subTest(code=code):
                tree = TREE | {"src/Platform.Core/Later.cs": plain + code + "\n"}
                self.refused("may not be changed", {"path": "src/Platform.Core/Later.cs", "find": "=> 1;", "replace": "=> 2;"}, NEW, tree=tree)
        # A comment says nothing about what the code does, and a CancellationToken is no secret.
        for code in ("// The secret is checked before this.", "/// <summary>No password here.</summary>", "Task A(CancellationToken cancel) => B(cancel);"):
            tree = TREE | {"src/Platform.Core/Later.cs": plain + code + "\n"}
            self.assertEqual(patch_rules.problems([{"path": "src/Platform.Core/Later.cs", "find": "=> 1;", "replace": "=> 2;"}, NEW], tree), [])

    def test_no_line_about_them_is_added(self):
        for added in ("var secret = one;", "var x = password;", 'var h = "Authorization";', "var t = token;", "var s = signature;", 'var q = "GRANT ALL";'):
            with self.subTest(added=added):
                self.refused("A line about", FIX | {"replace": f"a > b; {added}"}, NEW)
        # A member that is only called Token is none of them.
        self.assertEqual(patch_rules.problems([FIX | {"replace": "a > b /* claim.Token limit.Token */"}, NEW], TREE), [])
        # The new test may need them, to set up what it tests.
        self.assertEqual(patch_rules.problems([FIX, NEW | {"replace": TEST + "// var secret = one;\n"}], TREE), [])

    def test_the_two_receivers_that_a_fix_may_reach(self):
        """They check or use what the others are refused for, and most errors in what is kept are in them. So only their other lines
        may change, and nothing up to the check of a signature."""
        path = "src/Platform.Receiving/Receiver.cs"
        text = ("class Receiver(byte[] secret)\n{\n    void Take()\n    {\n        var size = 1;\n        if (!delivery.IsSignedBy([secret], body))\n"
                "            return Refuse(401, \"wrong signature\");\n\n        Keep(size);\n    }\n}\n")
        tree = TREE | {path: text}
        self.assertEqual(patch_rules.problems([{"path": path, "find": "Keep(size);", "replace": "Keep(size + 1);"}, NEW], tree), [])
        for find, replace in (("var size = 1;", "var size = 1;\n        return;"), ("    void Take()\n", "    void Take()\n    // x\n")):
            self.refused("up to the check of the signature", {"path": path, "find": find, "replace": replace}, NEW, tree=tree)
        self.refused("A line about", {"path": path, "find": '            return Refuse(401, "wrong signature");\n', "replace": ""}, NEW, tree=tree)

    def test_nothing_comes_between_a_check_and_what_it_guards(self):
        for path, check, after in (("src/Platform.Receiving/Receiver.cs", "        if (!delivery.IsSignedBy([secret], body))\n", "            return Refuse(401, Words);\n"),
                                   ("src/Platform.Receiving/Receiver.cs", "        if (!delivery.IsSignedBy([secret], body))\n", "        {\n            Count();\n            return Refuse(\n                401);\n        }\n"),
                                   ("src/Platform.Api/LiveFeed.cs", "        if (origins.Contains(origin))\n", "            headers.Add(origin);\n")):
            text = "class A\n{\n    void Take()\n    {\n" + check + after + "\n        Keep(1);\n    }\n}\n"
            tree = TREE | {path: text}
            with self.subTest(after=after):
                self.refused("may not", {"path": path, "find": check, "replace": check + "            if (false)\n"}, NEW, tree=tree)
                self.assertEqual(patch_rules.problems([{"path": path, "find": "Keep(1);", "replace": "Keep(2);"}, NEW], tree), [])

    def test_which_sites_may_read_stays(self):
        path = "src/Platform.Api/LiveFeed.cs"
        text = "class A\n{\n    void Take()\n    {\n        Keep(1);\n        Vary();\n        Cache(5);\n    }\n}\n"
        for added in ('response.Headers.AccessControlAllowOrigin = "*";', 'headers.Add(("access-control-allow-origin", value));', "app.UseCors();", "var any = settings.Origins;"):
            with self.subTest(added=added):
                self.refused("may not", {"path": path, "find": "Vary();", "replace": "Vary(); " + added}, NEW, tree=TREE | {path: text})
        self.assertEqual(patch_rules.problems([{"path": path, "find": "Cache(5);", "replace": "Cache(6);"}, NEW], TREE | {path: text}), [])

    def test_every_planted_error_can_still_be_mended(self):
        """The fix that puts back what was planted, in a file that holds no more than that. repair/rehearse.py does the same with the real files."""
        cases = json.loads(pathlib.Path(__file__).with_name("repair_cases.json").read_text())
        for name, case in cases.items():
            if not case["plant"]:
                continue
            tree = {}
            for one in case["plant"]:
                tree[one["path"]] = tree.get(one["path"], "") + one["replace"] + "\n// next\n"
            changes = [{"path": one["path"], "find": one["replace"], "replace": one["find"]} for one in case["plant"]]
            with self.subTest(case=name):
                self.assertEqual(patch_rules.problems([*changes, NEW], TREE | tree), [])

    def test_the_form(self):
        for changes in (None, {}, [], "x", [None], [FIX, NEW] * 11, [FIX | {"mode": "755"}, NEW], [{"path": FIX["path"], "find": "a"}, NEW], [FIX | {"replace": 1}, NEW], [FIX | {"find": None}, NEW]):
            with self.subTest(changes=str(changes)[:50]):
                self.assertEqual(patch_rules.problems(changes, TREE), ["The changes are not of the form that they have to be."])


if __name__ == "__main__":
    unittest.main()
