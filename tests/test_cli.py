"""End-to-end tests. Every test uses a throwaway folder for the vault, the log and
the project, and only fake values, so a real vault or log is never touched."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
FAKE = "sk-test-0123456789abcdefghij"
FAKE2 = "other-fake-value-9876543210"


def printer(name):
    """A child command that prints the variable NAME (or <unset>)."""
    return [sys.executable, "-c",
            "import os,sys; print('value=' + os.environ.get(%r, '<unset>')); "
            "print('err=' + os.environ.get(%r, '<unset>'), file=sys.stderr)" % (name, name)]


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = self._tmp.name
        self.vault = os.path.join(root, "vault")
        self.logpath = os.path.join(root, "log", "keycourier.log")
        self.project = os.path.join(root, "project")
        os.makedirs(self.vault)
        os.makedirs(os.path.join(self.project, ".git"))

    def write(self, rel, text):
        path = os.path.join(self.project, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return path

    def run_tool(self, *args, stdin=None, env_extra=None):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("ANAHTARLA", "KEYCOURIER"))
               and k not in ("API_KEY", "TOKEN", "OTHER")}
        env.update(KEYCOURIER_VAULT=self.vault, KEYCOURIER_LOG=self.logpath,
                   PYTHONPATH=SRC, PYTHONIOENCODING="utf-8",
                   KEYCOURIER_NO_NOTIFY="1", KEYCOURIER_LANG="en")
        env.update(env_extra or {})
        p = subprocess.run([sys.executable, "-m", "keycourier"] + list(args),
                           cwd=self.project, env=env, input=stdin if stdin is not None else "",
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        return p.returncode, p.stdout, p.stderr

    def read_log(self):
        if not os.path.exists(self.logpath):
            return ""
        with open(self.logpath, encoding="utf-8") as f:
            return f.read()


class GivesAndMasks(Base):
    def test_value_reaches_program_and_is_masked(self):
        f = self.write("keys.env", "API_KEY=%s\n" % FAKE)
        code, out, err = self.run_tool("-f", f, "-a", "API_KEY", "--", *printer("API_KEY"))
        self.assertEqual(code, 0, err)
        self.assertIn("value=***API_KEY***", out)
        self.assertIn("err=***API_KEY***", err)
        self.assertNotIn(FAKE, out + err)

    def test_only_named_key_is_given(self):
        f = self.write("keys.env", "API_KEY=%s\nOTHER=%s\n" % (FAKE, FAKE2))
        code, out, _ = self.run_tool("-f", f, "-a", "API_KEY", "--", *printer("OTHER"))
        self.assertEqual(code, 0)
        self.assertIn("value=<unset>", out)

    def test_target_name_mapping(self):
        f = self.write("keys.env", "API_KEY=%s\n" % FAKE)
        code, out, _ = self.run_tool("-f", f, "-a", "TOKEN=API_KEY", "--", *printer("TOKEN"))
        self.assertEqual(code, 0)
        self.assertIn("value=***TOKEN***", out)

    def test_quotes_and_inline_comment(self):
        f = self.write("keys.env", 'API_KEY="%s"\nexport OTHER=%s # note\n' % (FAKE, FAKE2))
        _, out, _ = self.run_tool("-f", f, "--", *printer("OTHER"))
        self.assertIn("value=***OTHER***", out)
        self.assertNotIn(FAKE2, out)

    def test_exit_code_passes_through(self):
        f = self.write("keys.env", "API_KEY=%s\n" % FAKE)
        code, _, _ = self.run_tool("-f", f, "--", sys.executable, "-c", "raise SystemExit(7)")
        self.assertEqual(code, 7)

    def test_existing_env_kept_unless_override(self):
        f = self.write("keys.env", "API_KEY=%s\n" % FAKE)
        _, out, _ = self.run_tool("-f", f, "--", *printer("API_KEY"),
                                  env_extra={"API_KEY": "from-environment"})
        self.assertIn("value=from-environment", out)
        _, out, _ = self.run_tool("-f", f, "--override", "--", *printer("API_KEY"),
                                  env_extra={"API_KEY": "from-environment"})
        self.assertIn("value=***API_KEY***", out)

    def test_single_value_file(self):
        f = self.write("openrouter.key", FAKE + "\n")
        _, out, _ = self.run_tool("-f", f, "--", *printer("OPENROUTER_KEY"))
        self.assertIn("value=***OPENROUTER_KEY***", out)
        _, out, _ = self.run_tool("-f", f, "-a", "MY_KEY", "--", *printer("MY_KEY"))
        self.assertIn("value=***MY_KEY***", out)

    def test_encrypted_file_skipped(self):
        path = os.path.join(self.project, "enc.env")
        with open(path, "wb") as fh:
            fh.write(b"U2FsdGVkX1+abcdefghijklmnop")
        code, _, err = self.run_tool("-f", path, "--", *printer("API_KEY"))
        self.assertNotEqual(code, 0)
        self.assertIn("encrypted", err)

    def test_command_not_found(self):
        f = self.write("keys.env", "API_KEY=%s\n" % FAKE)
        code, _, err = self.run_tool("-f", f, "--", "no-such-command-xyz")
        self.assertEqual(code, 127)
        self.assertIn("command not found", err)

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_windows_cmd_shim_by_bare_name(self):
        # tools like npx and npm are .cmd files on Windows; they must be found by name
        bindir = os.path.join(self._tmp.name, "bin")
        os.makedirs(bindir)
        with open(os.path.join(bindir, "fakeshim.cmd"), "w") as fh:
            fh.write("@echo shim=%API_KEY%\r\n")
        f = self.write("keys.env", "API_KEY=%s\n" % FAKE)
        code, out, err = self.run_tool("-f", f, "--", "fakeshim",
                                       env_extra={"PATH": bindir + os.pathsep + os.environ["PATH"]})
        self.assertEqual(code, 0, err)
        self.assertIn("shim=***API_KEY***", out)


class Listing(Base):
    def test_list_shows_names_not_values(self):
        f = self.write("keys.env", "# used for the test api\n# old=%s\nAPI_KEY=%s\n" % (FAKE2, FAKE))
        code, out, _ = self.run_tool("-f", f, "--list")
        self.assertEqual(code, 0)
        self.assertIn("API_KEY", out)
        self.assertIn("used for the test api", out)
        self.assertNotIn(FAKE, out)
        self.assertNotIn(FAKE2, out)

    def test_turkish_alias(self):
        f = self.write("keys.env", "API_KEY=%s\n" % FAKE)
        code, out, _ = self.run_tool("-f", f, "--liste")
        self.assertEqual(code, 0)
        self.assertIn("API_KEY", out)

    def test_auto_find(self):
        self.write(".env", "API_KEY=%s\n" % FAKE)
        self.write(".secrets/extra.env", "OTHER=%s\n" % FAKE2)
        code, out, _ = self.run_tool("--list")
        self.assertEqual(code, 0)
        self.assertIn("API_KEY", out)
        self.assertIn("OTHER", out)
        _, out, _ = self.run_tool("-s", "extra", "--", *printer("OTHER"))
        self.assertIn("value=***OTHER***", out)


class Vault(Base):
    def make_service(self, name, text):
        os.makedirs(os.path.join(self.vault, name))
        with open(os.path.join(self.vault, name, "key.env"), "w", encoding="utf-8") as f:
            f.write(text)

    def test_service(self):
        self.make_service("acmeproxy", "TOKEN=%s\n" % FAKE)
        code, out, _ = self.run_tool("-k")
        self.assertEqual(code, 0)
        self.assertIn("acmeproxy", out)
        _, out, _ = self.run_tool("-k", "acmeproxy", "-a", "TOKEN", "--", *printer("TOKEN"))
        self.assertIn("value=***TOKEN***", out)

    def test_service_suggestion(self):
        self.make_service("acmeproxy", "TOKEN=%s\n" % FAKE)
        self.make_service("mailer-demo", "TOKEN=%s\n" % FAKE)
        code, _, err = self.run_tool("-k", "acmeprxy", "--list")
        self.assertEqual(code, 2)
        self.assertIn("Did you mean: acmeproxy", err)
        _, _, err = self.run_tool("-k", "mailer", "--list")
        self.assertIn("Did you mean: mailer-demo", err)

    def test_save_from_stdin(self):
        code, out, err = self.run_tool("--save", "demo", "API_KEY", "demo key", "--stdin",
                                       stdin=FAKE + "\n")
        self.assertEqual(code, 0, err)
        self.assertNotIn(FAKE, out + err)
        _, out, _ = self.run_tool("-k", "demo", "--list")
        self.assertIn("API_KEY", out)
        self.assertIn("demo key", out)
        # saving a different value again is refused until --overwrite is given
        path = os.path.join(self.vault, "demo", "key.env")
        code, out, err = self.run_tool("--save", "demo", "API_KEY", "--stdin", stdin=FAKE2)
        self.assertEqual(code, 3)
        self.assertIn("--overwrite", err)
        with open(path, encoding="utf-8") as f:
            self.assertNotIn(FAKE2, f.read())
        code, out, err = self.run_tool("--save", "demo", "API_KEY", "--stdin", "--overwrite",
                                       stdin=FAKE2)
        self.assertEqual(code, 0, err)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.count("API_KEY="), 1)
        self.assertIn(FAKE2, text)


class Log(Base):
    def test_errors_are_logged(self):
        f = self.write("keys.env", "API_KEY=%s\n" % FAKE)
        code, _, err = self.run_tool("-f", f, "-a", "MISSING", "--", *printer("X"))
        self.assertEqual(code, 2)
        self.assertIn("Names in the files: API_KEY", err)
        self.assertIn("ERROR", self.read_log())

    def test_report_masks_long_tokens(self):
        code, out, _ = self.run_tool("--report", "tried key", FAKE, "and it failed")
        self.assertEqual(code, 0)
        log = self.read_log()
        self.assertIn("REPORT", log)
        self.assertNotIn(FAKE, log)
        _, out, _ = self.run_tool("--reports")
        self.assertIn("tried key", out)


class Fixes(Base):
    def test_quoted_value_with_inline_comment(self):
        f = self.write("keys.env", 'API_KEY="%s" # prod\r\nOTHER=\'%s\'\r\n' % (FAKE, FAKE2))
        _, out, _ = self.run_tool("-f", f, "--", sys.executable, "-c",
                                  "import os; print(os.environ['API_KEY'] == %r, os.environ['OTHER'] == %r)"
                                  % (FAKE, FAKE2))
        self.assertIn("True True", out)

    def test_utf16_file_from_windows_powershell(self):
        path = os.path.join(self.project, "u16.env")
        with open(path, "wb") as fh:
            fh.write(("API_KEY=%s\r\n" % FAKE).encode("utf-16"))
        code, out, err = self.run_tool("-f", path, "--", *printer("API_KEY"))
        self.assertEqual(code, 0, err)
        self.assertIn("value=***API_KEY***", out)

    def test_overridden_value_not_shown_in_comments(self):
        a = self.write("a.env", "API_KEY=oldsecret1\n# backup oldsecret1\n")
        b = self.write("b.env", "API_KEY=newsecret2\n")
        _, out, _ = self.run_tool("-f", a, "-f", b, "--list")
        self.assertNotIn("oldsecret1", out)
        self.assertIn("overridden by a later file", out)

    def test_order_of_sources(self):
        os.makedirs(os.path.join(self.vault, "svc"))
        with open(os.path.join(self.vault, "svc", "key.env"), "w") as fh:
            fh.write("API_KEY=from-vault-123456\n")
        f = self.write("keys.env", "API_KEY=from-file-1234567\n")
        check = [sys.executable, "-c", "import os; print(os.environ['API_KEY'][:9])"]
        _, out, _ = self.run_tool("-f", f, "-k", "svc", "--", *check)
        self.assertIn("from-vaul", out)
        _, out, _ = self.run_tool("-k", "svc", "-f", f, "--", *check)
        self.assertIn("from-file", out)

    def test_empty_service_is_an_error_not_a_fallback(self):
        os.makedirs(os.path.join(self.vault, "empty"))
        self.write(".env", "API_KEY=%s\n" % FAKE)
        code, _, err = self.run_tool("-k", "empty", "--", *printer("API_KEY"))
        self.assertEqual(code, 2)
        self.assertIn("empty", err)

    def test_closed_pipe_does_not_crash(self):
        f = self.write("keys.env", "API_KEY=%s\n" % FAKE)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("ANAHTARLA", "KEYCOURIER"))}
        env.update(KEYCOURIER_VAULT=self.vault, KEYCOURIER_LOG=self.logpath, PYTHONPATH=SRC,
                   KEYCOURIER_NO_NOTIFY="1")
        tool = subprocess.Popen([sys.executable, "-m", "keycourier", "-f", f, "--", sys.executable,
                                 "-c", "[print(i) for i in range(200000)]"],
                                cwd=self.project, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
        tool.stdout.readline()
        tool.stdout.close()
        _, err = tool.communicate(timeout=60)
        self.assertNotIn(b"Traceback", err)

    def test_turkish_aliases_and_env_names(self):
        f = self.write("keys.env", "API_KEY=%s\n" % FAKE)
        _, out, _ = self.run_tool("-f", f, "--ez", "--", *printer("API_KEY"),
                                  env_extra={"API_KEY": "from-environment"})
        self.assertIn("value=***API_KEY***", out)
        code, _, _ = self.run_tool("--bildir", "alias report",
                                   env_extra={"KEYCOURIER_LOG": "", "ANAHTARLA_GUNLUK": self.logpath})
        self.assertEqual(code, 0)
        _, out, _ = self.run_tool("--bildirimler", "1")
        self.assertIn("alias report", out)
        code, _, _ = self.run_tool("--kaydet", "x", "API_KEY", "--stdin", stdin=FAKE,
                                   env_extra={"KEYCOURIER_VAULT": "", "ANAHTARLA_KASA": self.vault})
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isfile(os.path.join(self.vault, "x", "key.env")))

    def test_turkish_messages_for_people(self):
        code, out, _ = self.run_tool("--save", "p0", "API_KEY", "--stdin", stdin=FAKE,
                                     env_extra={"KEYCOURIER_LANG": "", "LC_ALL": "", "LANGUAGE": "",
                                                "LC_MESSAGES": "", "LANG": "tr_TR.UTF-8"})
        self.assertEqual(code, 0)
        self.assertIn("kaydedildi", out)
        _, out, _ = self.run_tool("--save", "p1", "API_KEY", "--stdin", stdin=FAKE,
                                  env_extra={"KEYCOURIER_LANG": "en", "LANG": "tr_TR.UTF-8"})
        self.assertIn("saved:", out)
        _, _, err = self.run_tool("--kaydet", "p", stdin=FAKE, env_extra={"KEYCOURIER_LANG": "tr"})
        self.assertIn("kullanım", err)
        base = {"KEYCOURIER_LANG": "", "LC_MESSAGES": "", "LANGUAGE": ""}
        for n, (extra, turkish) in enumerate((({"LC_ALL": "C", "LANG": "tr_TR.UTF-8"}, False),
                               ({"LC_ALL": "", "LANG": "en_US.UTF-8", "LANGUAGE": "tr:en"}, True),
                               ({"LC_ALL": "", "LANG": "tr_TR.UTF-8", "LANGUAGE": "en"}, False))):
            _, out, _ = self.run_tool("--save", "q%d" % n, "API_KEY", "--stdin", stdin=FAKE,
                                      env_extra=dict(base, **extra))
            self.assertIn("kaydedildi" if turkish else "saved:", out, extra)
        self.assertNotIn(FAKE, out + err)

    @unittest.skipIf(os.name == "nt", "the Windows default lives in LOCALAPPDATA")
    def test_original_vault_and_log_still_used(self):
        home = os.path.join(self._tmp.name, "oldhome")
        old_vault = os.path.join(home, ".config", "anahtarlar", "svc")
        os.makedirs(old_vault)
        with open(os.path.join(old_vault, "anahtar.env"), "w", encoding="utf-8") as f:
            f.write("API_KEY=%s\n" % FAKE)
        old_log = os.path.join(home, ".local", "share", "anahtarla.log")
        os.makedirs(os.path.dirname(old_log))
        with open(old_log, "w", encoding="utf-8") as f:
            f.write("2020-01-01 00:00:00\tHATA\t/x\told entry\n")
        env = {"HOME": home, "KEYCOURIER_VAULT": "", "KEYCOURIER_LOG": ""}
        _, out, _ = self.run_tool("-k", "svc", "-a", "API_KEY", "--", *printer("API_KEY"),
                                  env_extra=env)
        self.assertIn("value=***API_KEY***", out)
        self.run_tool("--report", "goes to the old log", env_extra=env)
        with open(old_log, encoding="utf-8") as f:
            self.assertIn("goes to the old log", f.read())

    @unittest.skipIf(os.name == "nt", "POSIX permissions only")
    def test_saved_key_is_private(self):
        self.run_tool("--save", "p", "API_KEY", "--stdin", stdin=FAKE)
        mode = os.stat(os.path.join(self.vault, "p", "key.env")).st_mode & 0o777
        self.assertEqual(mode, 0o600)
        self.assertEqual(os.stat(os.path.join(self.vault, "p")).st_mode & 0o777, 0o700)


def git(folder, *args):
    subprocess.run(["git", "-C", folder] + list(args), check=True, capture_output=True)


@unittest.skipUnless(shutil.which("git"), "needs git")
class SaveToFile(Base):
    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self._tmp.name, "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q")
        self.env = os.path.join(self.repo, ".env")

    def put(self, rel, text, newline="\n"):
        path = os.path.join(self.repo, rel)
        with open(path, "w", encoding="utf-8", newline=newline) as f:
            f.write(text)
        return path

    def content(self):
        with open(self.env, encoding="utf-8", newline="") as f:
            return f.read()

    def save(self, *extra, value=FAKE):
        return self.run_tool("--save", "--file", self.env, "API_KEY", *extra, "--stdin",
                             stdin=value)

    def test_adds_to_ignored_file_and_keeps_other_lines(self):
        self.put(".gitignore", ".env\n")
        self.put(".env", "# project\r\nOTHER=1\r\n", newline="")
        code, out, err = self.save("payments")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.content(),
                         "# project\r\nOTHER=1\r\n# payments\r\nAPI_KEY=%s\r\n" % FAKE)
        self.assertNotIn(FAKE, out + err)

    def test_new_file_is_created(self):
        self.put(".gitignore", ".env\n")
        code, _, err = self.save()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.content(), "API_KEY=%s\n" % FAKE)

    def test_warns_when_git_would_get_it_in_plain_text(self):
        self.put(".env", "OTHER=1\n")
        code, out, err = self.save()
        self.assertEqual(code, 0, err)
        self.assertIn("WARNING", out)
        self.assertIn("not ignored by git", out)
        self.assertEqual(self.content(), "OTHER=1\nAPI_KEY=%s\n" % FAKE)
        git(self.repo, "add", ".env")
        code, out, err = self.run_tool("--save", "--file", self.env, "SECOND", "--stdin",
                                       stdin=FAKE2)
        self.assertEqual(code, 0, err)
        self.assertIn("tracked by git", out)
        self.assertNotIn(FAKE, out + err + self.read_log())
        self.assertNotIn(FAKE2, out + err + self.read_log())

    def test_no_warning_when_ignored(self):
        self.put(".gitignore", ".env\n")
        _, out, _ = self.save()
        self.assertNotIn("WARNING", out)

    def test_transcrypt_style_filter_is_fine(self):
        self.put(".gitattributes", ".env filter=crypt diff=crypt merge=crypt\n")
        git(self.repo, "config", "filter.crypt.clean", "cat")
        self.put(".env", "OTHER=1\n")
        git(self.repo, "add", ".env")
        code, out, err = self.save()
        self.assertEqual(code, 0, err)
        self.assertIn("filter: crypt", out)
        self.assertNotIn("WARNING", out)
        self.assertIn(FAKE, self.content())

    def test_crypt_filter_not_set_up_warns(self):
        # a fresh clone of a transcrypt repo before it is unlocked
        self.put(".gitattributes", ".env filter=crypt diff=crypt merge=crypt\n")
        code, out, err = self.save()
        self.assertEqual(code, 0, err)
        self.assertIn("WARNING", out)
        self.assertIn("not set up", out)

    def test_outside_git_relative_path_and_no_trailing_newline(self):
        plain = os.path.join(self._tmp.name, "plain")
        os.makedirs(plain)
        with open(os.path.join(plain, "app.env"), "w", encoding="utf-8", newline="") as f:
            f.write("A=1")
        p = subprocess.run([sys.executable, "-m", "keycourier", "--save", "--file", "app.env",
                            "API_KEY", "--stdin"], cwd=plain, input=FAKE, capture_output=True,
                           text=True, encoding="utf-8",
                           env=dict(os.environ, PYTHONPATH=SRC, KEYCOURIER_LANG="en",
                                    PYTHONIOENCODING="utf-8",
                                               KEYCOURIER_LOG=self.logpath,
                                               KEYCOURIER_NO_NOTIFY="1"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("WARNING", p.stdout)
        with open(os.path.join(plain, "app.env"), encoding="utf-8", newline="") as f:
            self.assertEqual(f.read(), "A=1\nAPI_KEY=%s\n" % FAKE)

    def test_bom_mode_duplicates_and_note(self):
        self.put(".gitignore", ".env\n")
        with open(self.env, "w", encoding="utf-8-sig", newline="") as f:
            f.write("API_KEY=a-first-value-123\nB=2\nAPI_KEY=a-second-value-456\n")
        if os.name != "nt":
            os.chmod(self.env, 0o640)
        code, _, err = self.save("new note", "--overwrite")
        self.assertEqual(code, 0, err)
        with open(self.env, "rb") as f:
            raw = f.read()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(raw[3:].decode(), "# new note\nAPI_KEY=%s\nB=2\n" % FAKE)
        if os.name != "nt":
            self.assertEqual(os.stat(self.env).st_mode & 0o777, 0o640)
        self.assertEqual([n for n in os.listdir(self.repo) if n.startswith(".keycourier")], [])

    @unittest.skipIf(os.name == "nt", "POSIX permissions and symlinks")
    def test_new_file_private_and_symlink_kept(self):
        self.put(".gitignore", "*.env\n.env\n")
        code, _, err = self.save()
        self.assertEqual(code, 0, err)
        self.assertEqual(os.stat(self.env).st_mode & 0o777, 0o600)
        link = os.path.join(self.repo, "link.env")
        os.symlink(self.env, link)
        code, _, err = self.run_tool("--save", "--file", link, "OTHER_KEY", "--stdin", stdin=FAKE2)
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.islink(link))
        self.assertIn("OTHER_KEY=%s" % FAKE2, self.content())

    def test_bad_options_and_binary_file(self):
        self.put(".gitignore", ".env\n")
        code, _, err = self.run_tool("--save", "--file", self.env, "API_KEY", "--overwite",
                                     "--stdin", stdin=FAKE)
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(self.env))
        code, _, err = self.run_tool("--save", "--file", "", "API_KEY", "--stdin", stdin=FAKE)
        self.assertEqual(code, 2)
        self.assertIn("--file needs a path", err)
        with open(self.env, "wb") as f:
            f.write(b"A=1\x00\n")
        code, _, err = self.save()
        self.assertEqual(code, 2)
        with open(self.env, "rb") as f:
            self.assertEqual(f.read(), b"A=1\x00\n")

    def test_other_filter_is_not_taken_as_encryption(self):
        self.put(".gitattributes", ".env filter=lfs\n")
        code, out, err = self.save()
        self.assertEqual(code, 0, err)
        self.assertIn("WARNING", out)

    def test_different_value_needs_overwrite(self):
        self.put(".gitignore", ".env\n")
        self.put(".env", "A=1\nexport API_KEY='%s' # old\nB=2\n" % FAKE)
        code, out, err = self.save(value=FAKE)
        self.assertEqual(code, 0, err)
        self.assertIn("already has this value", out)
        code, out, err = self.save(value=FAKE2)
        self.assertEqual(code, 3)
        self.assertRegex(err, r"now: 28 bytes, fingerprint [0-9a-f]{8}; new: 27 bytes, "
                              r"fingerprint [0-9a-f]{8}")
        self.assertNotIn(FAKE, out + err + self.read_log())
        self.assertNotIn(FAKE2, out + err + self.read_log())
        self.assertNotIn(FAKE2, self.content())
        code, out, err = self.run_tool("--kaydet", "--dosya", self.env, "API_KEY",
                                       "--uzerine-yaz", "--stdin", stdin=FAKE2)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.content(), "A=1\nexport API_KEY=%s\nB=2\n" % FAKE2)

    def test_encrypted_or_sops_file_is_not_touched(self):
        self.put(".gitignore", ".env\n")
        for raw in (b"U2FsdGVkX1+abcdefghijklmnop\n", b"Salted__abcdefgh\n",
                    b"\x00GITCRYPT\x00abc", "A=1\n".encode("utf-16"), b"A=\xff\xfe1\n",
                    b"API=ENC[AES256_GCM,data:xx,type:str]\nsops_version=3.9.0\n"):
            with open(self.env, "wb") as f:
                f.write(raw)
            code, _, err = self.save()
            self.assertEqual(code, 2, (raw, err))
            with open(self.env, "rb") as f:
                self.assertEqual(f.read(), raw)


class Setup(Base):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self._tmp.name, "home")
        os.makedirs(os.path.join(self.home, ".claude"))
        os.makedirs(os.path.join(self.home, ".codex"))
        self.settings = os.path.join(self.home, ".claude", "settings.json")
        with open(self.settings, "w", encoding="utf-8") as f:
            json.dump({"model": "x", "permissions": {"deny": ["Read(**/.env)", "Bash(rm:*)"]}}, f)
        with open(os.path.join(self.home, ".codex", "AGENTS.md"), "w", encoding="utf-8") as f:
            f.write("# My rules\n- be nice\n")
        self.henv = {"HOME": self.home, "USERPROFILE": self.home,
                     "APPDATA": os.path.join(self.home, "AppData"),
                     "KEYCOURIER_VAULT": os.path.join(self.home, ".config", "keycourier", "vault")}

    def read(self, *parts):
        with open(os.path.join(self.home, *parts), encoding="utf-8") as f:
            return f.read()

    def test_needs_consent(self):
        code, out, _ = self.run_tool("--setup", env_extra=self.henv)
        self.assertEqual(code, 1)
        self.assertIn("Nothing changed", out)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude", "CLAUDE.md")))

    def test_setup_and_remove(self):
        code, out, err = self.run_tool("--setup", "--yes", env_extra=self.henv)
        self.assertEqual(code, 0, err)
        self.assertIn("keycourier:start", self.read(".claude", "CLAUDE.md"))
        codex = self.read(".codex", "AGENTS.md")
        self.assertIn("- be nice", codex)
        self.assertIn("keycourier:start", codex)
        self.assertIn("name: keycourier", self.read(".agents", "skills", "keycourier", "SKILL.md"))
        self.assertIn("name: keycourier", self.read(".claude", "skills", "keycourier", "SKILL.md"))
        deny = json.loads(self.read(".claude", "settings.json"))["permissions"]["deny"]
        self.assertEqual(deny.count("Read(**/.env)"), 1)
        self.assertIn("Read(**/.secrets/**)", deny)
        self.assertIn("Read(**/.env.local)", deny)
        self.assertFalse(any("example" in r or r == "Read(**/.env.*)" for r in deny))
        self.assertIn("Read(~/.config/keycourier/vault/**)", deny)
        self.assertTrue(any(n.startswith("settings.json.keycourier-backup")
                            for n in os.listdir(os.path.join(self.home, ".claude"))))
        # running again does not duplicate anything
        self.run_tool("--kur", "--yes", env_extra=self.henv)
        self.assertEqual(self.read(".codex", "AGENTS.md").count("keycourier:start"), 1)
        code, _, err = self.run_tool("--setup", "--remove", "--yes", env_extra=self.henv)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(".codex", "AGENTS.md").strip(), "# My rules\n- be nice")
        self.assertNotIn("keycourier", self.read(".claude", "CLAUDE.md"))
        self.assertFalse(os.path.exists(os.path.join(self.home, ".agents", "skills", "keycourier")))
        data = json.loads(self.read(".claude", "settings.json"))
        # the user's own rules stay, including the one that existed before setup
        self.assertEqual(data["permissions"]["deny"], ["Read(**/.env)", "Bash(rm:*)"])
        self.assertEqual(data["model"], "x")

    def test_settings_with_comments_left_alone(self):
        with open(self.settings, "w", encoding="utf-8") as f:
            f.write('{ // my comment\n "model": "x" }')
        code, out, _ = self.run_tool("--setup", "--yes", env_extra=self.henv)
        self.assertEqual(code, 0)
        self.assertIn("left alone", out)
        self.assertIn("// my comment", self.read(".claude", "settings.json"))

    def write_home(self, rel, data, binary=False):
        path = os.path.join(self.home, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data if binary else data.encode("utf-8"))
        return path

    def test_broken_marker_file_is_not_touched(self):
        text = "# mine\n<!-- keycourier:start -->\nmy own rules\n" + "line\n" * 50
        self.write_home(".codex/AGENTS.md", text)
        for _ in range(2):
            code, out, _ = self.run_tool("--setup", "--yes", env_extra=self.henv)
            self.assertEqual(code, 0)
        self.assertIn("broken", out)
        self.assertEqual(self.read(".codex", "AGENTS.md"), text)
        self.run_tool("--setup", "--remove", "--yes", env_extra=self.henv)
        self.assertEqual(self.read(".codex", "AGENTS.md"), text)

    def test_odd_settings_are_left_alone_and_nothing_half_written(self):
        for odd in ('{"permissions": null}', '{"permissions": {"deny": null}}',
                    '{"permissions": {"deny": "Read(x)"}}', '[]'):
            self.write_home(".claude/settings.json", odd)
            code, out, err = self.run_tool("--setup", "--yes", env_extra=self.henv)
            self.assertEqual(code, 0, err)
            self.assertIn("left alone", out)
            self.assertNotIn("Traceback", err)
            self.assertEqual(self.read(".claude", "settings.json"), odd)

    def test_settings_with_bom(self):
        self.write_home(".claude/settings.json", b'\xef\xbb\xbf{"model": "x"}', binary=True)
        code, _, err = self.run_tool("--setup", "--yes", env_extra=self.henv)
        self.assertEqual(code, 0, err)
        data = json.loads(self.read(".claude", "settings.json"))
        self.assertEqual(data["model"], "x")
        self.assertIn("Read(**/.env)", data["permissions"]["deny"])

    def test_crlf_rule_file_keeps_crlf(self):
        self.write_home(".codex/AGENTS.md", "# mine\r\n- rule\r\n")
        self.run_tool("--setup", "--yes", env_extra=self.henv)
        with open(os.path.join(self.home, ".codex", "AGENTS.md"), "rb") as f:
            raw = f.read()
        self.assertIn(b"keycourier:start", raw)
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        self.run_tool("--setup", "--remove", "--yes", env_extra=self.henv)
        with open(os.path.join(self.home, ".codex", "AGENTS.md"), "rb") as f:
            self.assertEqual(f.read(), b"# mine\r\n- rule\r\n")

    def test_foreign_skill_is_kept(self):
        other = "---\nname: something-else\n---\nmine\n"
        self.write_home(".agents/skills/keycourier/SKILL.md", other)
        _, out, _ = self.run_tool("--setup", "--yes", env_extra=self.henv)
        self.assertIn("different skill", out)
        self.run_tool("--setup", "--remove", "--yes", env_extra=self.henv)
        self.assertEqual(self.read(".agents", "skills", "keycourier", "SKILL.md"), other)

    def test_nothing_to_remove(self):
        code, out, _ = self.run_tool("--setup", "--remove", env_extra=self.henv)
        self.assertEqual(code, 0)
        self.assertIn("Nothing to remove", out)

    def test_turkish_setup(self):
        tr = dict(self.henv, KEYCOURIER_LANG="tr")
        code, out, _ = self.run_tool("--kur", env_extra=tr)
        self.assertEqual(code, 1)
        self.assertIn("Hiçbir şey değişmedi", out)
        code, out, _ = self.run_tool("--kur", "--evet", env_extra=tr)
        self.assertEqual(code, 0)
        self.assertIn("Tamam", out)
        self.assertIn("keycourier:start", self.read(".claude", "CLAUDE.md"))
        code, out, _ = self.run_tool("--kur", "--kaldır", "--evet", env_extra=tr)
        self.assertEqual(code, 0)
        self.assertIn("Kaldırıldı", out)
        self.assertNotIn("keycourier", self.read(".claude", "CLAUDE.md"))

    @unittest.skipIf(os.name == "nt", "symlinks")
    def test_shared_rule_file_written_once(self):
        shared = self.write_home(".agents/AGENTS.md", "# shared\n")
        os.remove(os.path.join(self.home, ".codex", "AGENTS.md"))
        os.symlink(shared, os.path.join(self.home, ".codex", "AGENTS.md"))
        os.makedirs(os.path.join(self.home, ".gemini"))
        os.symlink(shared, os.path.join(self.home, ".gemini", "GEMINI.md"))
        self.run_tool("--setup", "--yes", env_extra=self.henv)
        self.assertEqual(self.read(".agents", "AGENTS.md").count("keycourier:start"), 1)
        self.assertTrue(os.path.islink(os.path.join(self.home, ".codex", "AGENTS.md")))

    def test_version(self):
        with open(os.path.join(os.path.dirname(SRC), "pyproject.toml"), encoding="utf-8") as f:
            version = re.search(r'(?m)^version = "([^"]+)"', f.read()).group(1)
        for flag in ("--version", "--surum", "--sürüm"):
            code, out, _ = self.run_tool(flag)
            self.assertEqual(code, 0)
            self.assertEqual(out.strip(), "keycourier " + version)

    def test_repo_skill_matches_packaged_skill(self):
        root = os.path.dirname(SRC)
        with open(os.path.join(root, "skills", "keycourier", "SKILL.md"), encoding="utf-8") as a, \
                open(os.path.join(SRC, "keycourier", "SKILL.md"), encoding="utf-8") as b:
            self.assertEqual(a.read(), b.read())


class SaveKeepsValue(Base):
    """A saved value must come back to the program exactly as it was given (issue #1)."""

    def round_trip(self, value, stdin=None, service="rt"):
        code, out, err = self.run_tool("--save", service, "API_KEY", "--stdin",
                                       stdin=value if stdin is None else stdin)
        self.assertEqual(code, 0, err)
        expected = self.write("expected.txt", value)
        check = ("import os,sys; v=os.environ['API_KEY']; "
                 "print('same' if v == open(sys.argv[1], encoding='utf-8', newline='').read() "
                 "else 'diff %d' % len(v))")
        code, run_out, run_err = self.run_tool("-k", service, "-a", "API_KEY", "--",
                                               sys.executable, "-c", check, expected)
        self.assertEqual(code, 0, run_err)
        self.assertEqual(run_out.strip(), "same")
        return out, err

    def test_json_with_pem_keeps_spaces(self):
        pem = "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBg kqhkiG9w0BAQEFAASC\n-----END PRIVATE KEY-----\n"
        value = json.dumps({"type": "service_account", "private_key": pem})
        out, err = self.round_trip(value, stdin=value + "\n")
        self.assertNotIn("warning", err)
        self.assertNotIn(pem[:20], out + err)
        with open(os.path.join(self.vault, "rt", "key.env"), encoding="utf-8") as f:
            self.assertIn("API_KEY=" + value + "\n", f.read())

    def test_password_with_spaces_and_hash(self):
        self.round_trip("my pass #1 and\tmore")

    def test_value_wrapped_in_quotes(self):
        self.round_trip('"quoted"')
        self.round_trip("'single' and \"double\"", service="rt2")

    def test_line_breaks_are_removed_with_a_warning(self):
        out, err = self.round_trip(FAKE, stdin=FAKE[:10] + "\r\n" + FAKE[10:] + "\n")
        self.assertIn("2 line-break characters were removed", err)
        self.assertNotIn(FAKE, out + err)

    def test_quote_inside_uses_double_quotes(self):
        self.round_trip("it's #1")
        with open(os.path.join(self.vault, "rt", "key.env"), encoding="utf-8") as f:
            self.assertIn('API_KEY="it\'s #1"', f.read())
        # the same value again changes nothing, a different one is refused
        code, out, _ = self.run_tool("--save", "rt", "API_KEY", "--stdin", stdin="it's #1")
        self.assertEqual(code, 0)
        self.assertIn("already has this value", out)
        code, _, _ = self.run_tool("--save", "rt", "API_KEY", "--stdin", stdin="it's #2")
        self.assertEqual(code, 3)

    def test_other_line_ends_are_removed_too(self):
        _, err = self.round_trip("abcdefgh", stdin="abc\u2028def\x0bgh")
        self.assertIn("2 line-break characters were removed", err)

    def test_nul_is_refused(self):
        code, _, err = self.run_tool("--save", "rt", "API_KEY", "--stdin", stdin="abc\x00def")
        self.assertEqual(code, 2, err)
        self.assertFalse(os.path.exists(os.path.join(self.vault, "rt", "key.env")))

    def test_project_file_round_trip(self):
        value = 'pass with spaces #1 {"a": "b"}'
        env = self.write("app.env", "OTHER=1\n")
        code, _, err = self.run_tool("--save", "--file", env, "API_KEY", "--stdin", stdin=value)
        self.assertEqual(code, 0, err)
        expected = self.write("expected.txt", value)
        check = ("import os,sys; print('same' if os.environ['API_KEY'] == "
                 "open(sys.argv[1], encoding='utf-8').read() else 'diff')")
        code, out, err = self.run_tool("-f", env, "-a", "API_KEY", "--",
                                       sys.executable, "-c", check, expected)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "same")

    def test_value_that_cannot_read_back_is_refused(self):
        code, _, err = self.run_tool("--save", "rt", "API_KEY", "--stdin",
                                     stdin="'a' #b\"")
        self.assertEqual(code, 2, err)
        self.assertFalse(os.path.exists(os.path.join(self.vault, "rt", "key.env")))


FAKE_PEM = ("-----BEGIN PRIVATE KEY-----\n"
            + "".join("MIIEfake%02dTESTONLYabcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJ\n" % i
                      for i in range(3))
            + "-----END PRIVATE KEY-----\n")
FAKE_SA = {"type": "service_account", "project_id": "demo-project",
           "private_key_id": "0123456789abcdef0123456789abcdef01234567",
           "private_key": FAKE_PEM, "client_email": "demo@demo-project.iam.example.com"}


class JsonKeyFile(Base):
    """A whole JSON document (e.g. a service-account key) in a file is one value (issue #2)."""

    def setUp(self):
        super().setUp()
        self.folder = os.path.join(self.vault, "google")
        os.makedirs(self.folder)
        self.sa = os.path.join(self.folder, "service-account.json")
        with open(self.sa, "w", encoding="utf-8") as f:
            json.dump(FAKE_SA, f, indent=2)
        self.expected = self.write("expected.json", json.dumps(FAKE_SA))

    def child(self, code):
        return [sys.executable, "-c", "import json,os,sys; v=os.environ[sys.argv[1]]; " + code]

    def assert_no_pem(self, text):
        for line in FAKE_PEM.splitlines()[1:-1]:
            self.assertNotIn(line[:20], text)

    def test_given_as_one_value(self):
        check = self.child("print('same' if json.loads(v) == json.load(open(sys.argv[2])) "
                           "else 'diff')")
        for source in (["-k", "google"], ["-f", self.sa]):
            code, out, err = self.run_tool(*source, "-a", "SERVICE_ACCOUNT_JSON", "--",
                                           *check, "SERVICE_ACCOUNT_JSON", self.expected)
            self.assertEqual(code, 0, err)
            self.assertEqual(out.strip(), "same")
            self.assertNotIn("skipped", err)
        _, out, _ = self.run_tool("-k", "google", "--list")
        self.assertIn("SERVICE_ACCOUNT_JSON", out)
        self.assertNotIn("demo-project", out)

    def test_renamed_with_target(self):
        # the type field itself is masked in the output, so compare it inside the program
        check = self.child("print(json.loads(v)['type'] == 'service_account')")
        for asked, var in (("GOOGLE_SA", "GOOGLE_SA"), ("SA=SERVICE_ACCOUNT_JSON", "SA")):
            code, out, err = self.run_tool("-k", "google", "-a", asked, "--", *check, var)
            self.assertEqual(code, 0, err)
            self.assertEqual(out.strip(), "True")

    def test_two_json_files_are_not_mixed_up(self):
        with open(os.path.join(self.folder, "zz-other.json"), "w", encoding="utf-8") as f:
            json.dump({"type": "other_account", "private_key": "z" * 40}, f, indent=2)
        check = self.child("print(json.loads(v)['type'] == 'service_account')")
        code, out, err = self.run_tool("-k", "google", "-a", "SERVICE_ACCOUNT_JSON", "--",
                                       *check, "SERVICE_ACCOUNT_JSON")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "True")
        # a new name cannot tell which file is meant: refused, names listed
        code, _, err = self.run_tool("-k", "google", "-a", "NEW_NAME", "--", *check, "NEW_NAME")
        self.assertEqual(code, 2)
        self.assertIn("SERVICE_ACCOUNT_JSON", err)
        self.assertIn("ZZ_OTHER_JSON", err)

    def test_array_bom_crlf_and_non_ascii(self):
        value = [{"password": "gizli_şifre_123456"}, "x\u2028y-line-separator"]
        path = os.path.join(self.folder, "list.json")
        with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
            json.dump(value, f, indent=2)
        expected = self.write("expected-list.json", json.dumps(value))
        check = self.child("print('same' if json.loads(v) == json.load(open(sys.argv[2], "
                           "encoding='utf-8')) else 'diff'); print(json.dumps(json.loads(v)))")
        code, out, err = self.run_tool("-f", path, "-a", "L", "--", *check, "L", expected)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines()[0], "same")
        self.assertNotIn("15fifre", out)
        self.assertNotIn("line-separator", out)

    def test_printed_value_is_masked(self):
        for code_text in ("print(v)", "print(json.loads(v))", "print(json.loads(v)['private_key'])",
                          "print(repr(json.loads(v)['private_key']))",
                          "print(json.dumps(json.loads(v), indent=2))"):
            code, out, err = self.run_tool("-k", "google", "-a", "SA", "--",
                                           *self.child(code_text), "SA")
            self.assertEqual(code, 0, err)
            self.assertIn("***SA***", out, code_text)
            self.assert_no_pem(out + err)

    def test_name_from_key_file_wins(self):
        with open(os.path.join(self.folder, "key.env"), "w", encoding="utf-8") as f:
            f.write("GEMINI_API_KEY=%s\n" % FAKE)
        expected = self.write("expected.txt", FAKE)
        check = self.child("print('same' if v == open(sys.argv[2]).read() else 'diff')")
        code, out, err = self.run_tool("-k", "google", "-a", "GEMINI_API_KEY", "--",
                                       *check, "GEMINI_API_KEY", expected)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "same")

    def test_other_multi_line_files_are_still_skipped(self):
        for name, text in (("notes.txt", "first line\nsecond line\n"),
                           ("broken.json", '{"a": 1,\n "b": }\n'),
                           ("dash.env", "MY-KEY=1\nOTHER-KEY=2\n")):
            path = self.write(name, text)
            _, out, err = self.run_tool("-f", path, "--", sys.executable, "-c", "pass")
            self.assertIn("is not a single line, skipped", err, name)
        self.assertIn("a name contains a dash", err)

    def test_save_pretty_json_from_stdin(self):
        pretty = json.dumps(FAKE_SA, indent=2)
        code, out, err = self.run_tool("--save", "g2", "SA_JSON", "--stdin", stdin=pretty + "\n")
        self.assertEqual(code, 0, err)
        self.assertNotIn("warning", err)
        self.assert_no_pem(out + err)
        check = self.child("print('same' if json.loads(v) == json.load(open(sys.argv[2])) "
                           "else 'diff')")
        code, out, err = self.run_tool("-k", "g2", "-a", "SA_JSON", "--",
                                       *check, "SA_JSON", self.expected)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "same")
        # the same JSON again (any layout) changes nothing; a different one is refused
        code, out, _ = self.run_tool("--save", "g2", "SA_JSON", "--stdin",
                                     stdin=json.dumps(FAKE_SA, indent=4))
        self.assertEqual(code, 0)
        self.assertIn("already has this value", out)
        other = dict(FAKE_SA, project_id="other-project")
        code, _, _ = self.run_tool("--save", "g2", "SA_JSON", "--stdin",
                                   stdin=json.dumps(other, indent=2))
        self.assertEqual(code, 3)
        code, _, err = self.run_tool("--save", "g2", "SA_JSON", "--stdin", "--overwrite",
                                     stdin=json.dumps(other, indent=2))
        self.assertEqual(code, 0, err)

    def test_save_json_with_line_separator_escape(self):
        pretty = '{\n  "a": "x\\u2028y"\n}'
        code, _, err = self.run_tool("--save", "g3", "J", "--stdin", stdin=pretty)
        self.assertEqual(code, 0, err)


if __name__ == "__main__":
    unittest.main()
