"""keycourier: hand secrets to a program without anyone (or any AI agent) seeing them.

USAGE
  keycourier -k <service> --list           names under the vault folder <service>/
  keycourier -k <service> -a NAME -- <cmd> give that service's key to the command
  keycourier -k                            list services in the vault
  keycourier -f <file> --list              show key NAMES and comments in a file
  keycourier -f <file> -a NAME -- <cmd>    give only NAME to the command
  keycourier -f <file> -- <cmd>            give every key in the file
  keycourier -- <cmd>                      no file given: search the project
  keycourier --list                        list what the project search finds

OPTIONS
  -k SERVICE   Every file in the vault folder SERVICE/ (repeatable). Vault:
               $KEYCOURIER_VAULT, default shown by `keycourier -k`.
  -f FILE      Secret file to use (repeatable). ~ is expanded. A file in another
               project is fine.
               -f, -k and -s can be mixed; they are read in the order given and a
               later one overrides an earlier one for the same name.
  -a NAME      Give only this key (repeatable). Without -a, all keys are given.
  -a TARGET=NAME
               Give the file's NAME to the program as TARGET (when the program
               expects a different name, e.g. -a GOOGLE_API_KEY=GEMINI_API_KEY).
               For a single-value file (no NAME=value lines, e.g. a .key file)
               this is the name the program sees; otherwise the name is derived
               from the file name (openrouter.key -> OPENROUTER_KEY).
  -s NAME      Shortcut for the project's .secrets/NAME.env.
  --override   Also replace names already set in the environment (default: keep).
  --list       Print names and comment lines WITHOUT values.

SAVING A KEY
  keycourier --save SERVICE NAME ["what it is for"]
               Reads the key from the clipboard and stores it as NAME=value in
               <vault>/SERVICE/key.env. The value is never printed. Add --stdin
               to read it from standard input instead of the clipboard.

TELLING YOUR AI AGENTS
  keycourier --setup [--yes]
               Shows, then (after you agree) writes: a short rule in each agent's
               instruction file, the keycourier skill, and for Claude Code a setting
               that blocks reading secret files (a backup is made first).
  keycourier --setup --remove
               Takes all of that back out.

REPORTING PROBLEMS
  keycourier --report "what you tried, what happened"
               Logged and shown to the owner as a desktop notification.
  keycourier --reports [DAYS]
               Recent reports and errors (default 7 days).
  The tool's own errors (missing file, unknown name, encrypted file...) are
  logged automatically. Never put a key VALUE in a report; long key-looking
  fragments are masked anyway.

GUARANTEES AND LIMITS
  - Values are never printed. If the program prints a value, it appears as
    ***NAME*** in the output (error messages included).
  - Comment lines are shown, but value-like parts in them (NAME=... or long
    key-looking words) are masked.
  - Files are never executed as shell scripts; only NAME=VALUE lines are read.
  - A file still encrypted with transcrypt/git-crypt/openssl is skipped with a
    warning.
  - Masking stops accidental leaks. It does not stop a program that is written
    on purpose to transform and print a value (reversed, split, encoded...).

AUTOMATIC SEARCH (when no -f/-k is given)
  From the working directory up to the git root (or the home folder): .env,
  .env.local and .secrets/*.env. A nearer file overrides a farther one.

TURKISH
  `anahtarla` is the same command under its Turkish name, and
  `anahtarla-kaydet` is the same as `keycourier-save`. Turkish option names
  work too: --liste, --ez, --bildir, --bildirimler, --kaydet, --kur (with
  --evet, --kaldir). Messages meant for a person (setup, saving a key) are in
  Turkish when the computer's language is Turkish; set KEYCOURIER_LANG=en or
  =tr to choose.
"""
import difflib
import os
import re
import shutil
import subprocess
import sys
import threading
import time

LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")
MIN_MASK_LEN = 6  # shorter values are not masked (1, true, prod... appear everywhere)
COMMENT_ASSIGN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*\s*=\s*)(\S+)")
LONG_TOKEN = re.compile(r"[A-Za-z0-9_\-+/=.\\:]{20,}")
WINDOWS = os.name == "nt"

ALIASES = {"--liste": "--list", "--ez": "--override", "--bildir": "--report",
           "--bildirimler": "--reports", "--kaydet": "--save", "--kur": "--setup"}
SETUP_ALIASES = {"--evet": "--yes", "--kaldir": "--remove", "--kaldır": "--remove"}


def _env(*names):
    for n in names:
        if os.environ.get(n):
            return os.environ[n]
    return None


def turkish():
    """Should messages meant for a person be in Turkish?"""
    choice = _env("KEYCOURIER_LANG")
    if choice:
        return choice.lower().startswith("tr")
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(name)
        if value:
            if value.split(".")[0].upper() in ("C", "POSIX"):
                return False
            # like gettext: LANGUAGE (e.g. set by KDE) wins over the locale for messages
            preferred = os.environ.get("LANGUAGE", "").split(":")[0]
            return (preferred or value).lower().startswith("tr")
    if WINDOWS:
        try:
            import ctypes
            return ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x1F
        except Exception:
            return False
    return False


def t(english, turkish_text):
    return turkish_text if turkish() else english


def _home():
    return os.path.expanduser("~")


def vault_dir():
    env = _env("KEYCOURIER_VAULT", "ANAHTARLA_VAULT", "ANAHTARLA_KASA")
    if env:
        return env
    legacy = os.path.join(_home(), ".config", "anahtarlar")  # the tool's original home
    if os.path.isdir(legacy):
        return legacy
    if WINDOWS and os.environ.get("APPDATA"):
        return os.path.join(os.environ["APPDATA"], "keycourier", "vault")
    return os.path.join(_home(), ".config", "keycourier", "vault")


def log_file():
    env = _env("KEYCOURIER_LOG", "ANAHTARLA_LOG", "ANAHTARLA_GUNLUK")
    if env:
        return env
    if WINDOWS and os.environ.get("LOCALAPPDATA"):
        return os.path.join(os.environ["LOCALAPPDATA"], "keycourier", "keycourier.log")
    legacy = os.path.join(_home(), ".local", "share", "anahtarla.log")
    if os.path.isfile(legacy):
        return legacy
    return os.path.join(_home(), ".local", "share", "keycourier.log")


def is_path(token):
    """Is the token a real file path? (an existing path, or one whose first two
    folders exist). Random keys do not pass."""
    try:
        if re.match(r"^[A-Za-z]:[\\/]", token):
            parts = re.split(r"[\\/]+", token)
            if os.path.exists(token):
                return True
            return len(parts) >= 3 and os.path.isdir(os.path.join(parts[0] + os.sep, parts[1]))
        if not token.startswith(("/", "./", "../")) or "/" not in token.strip("/"):
            return False
        full = os.path.abspath(token)
        if os.path.exists(full):
            return True
        parts = [p for p in full.replace("\\", "/").split("/") if p][:2]
        return len(parts) == 2 and os.path.isdir("/" + "/".join(parts))
    except Exception:
        return False


def mask_text(text):
    """Turns long key-looking tokens into ***; leaves file paths alone."""
    return LONG_TOKEN.sub(lambda m: m.group(0) if is_path(m.group(0)) else "***", text)


def log(kind, text):
    path = log_file()
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s\t%s\t%s\t%s\n" % (
                time.strftime("%Y-%m-%d %H:%M:%S"), kind, os.getcwd(),
                " ".join(mask_text(text).split())[:1000]))
    except Exception:
        pass


def error(message, code=2):
    print("keycourier: " + message, file=sys.stderr)
    log("ERROR", "%s  <<  keycourier %s" % (message, " ".join(sys.argv[1:])))
    return code


def notify(title, body):
    """Desktop notification on Linux and macOS. Returns False when none was shown."""
    if _env("KEYCOURIER_NO_NOTIFY", "ANAHTARLA_NO_NOTIFY") or WINDOWS:
        return False
    try:
        if sys.platform == "darwin":
            p = subprocess.run(["osascript", "-e", "on run argv",
                            "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
                            "-e", "end run", title, body],
                           timeout=5, capture_output=True)
        else:
            p = subprocess.run(["notify-send", "-a", "keycourier", "-u", "normal", title, body],
                               timeout=5, capture_output=True)
        return p.returncode == 0
    except Exception:
        return False


def report(text):
    if not text.strip():
        return error("--report needs a description")
    log("REPORT", text)
    shown = notify(t("keycourier: an agent reported a problem",
                     "keycourier: bir ajan sorun bildirdi"), mask_text(text)[:300])
    print("keycourier: report logged%s. If you can continue your task, continue; if not, "
          "tell the owner in plain words what you need."
          % (" and shown to the owner" if shown else " (the owner sees it with --reports)"))
    return 0


def show_reports(days):
    path = log_file()
    if not os.path.exists(path):
        print(t("no entries", "kayıt yok"))
        return 0
    since = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line[:10] >= since:
                print(line.rstrip("\n"))
    return 0


def same_path(a, b):
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def find_root(start):
    path = os.path.abspath(start)
    home = _home()
    while True:
        if os.path.exists(os.path.join(path, ".git")) or same_path(path, home):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return path
        path = parent


def auto_find(chosen):
    """File list ordered far to near (a nearer file comes later and overrides)."""
    start = os.getcwd()
    root = find_root(start)
    folders, path = [], start
    while True:
        folders.append(path)
        if path == root:
            break
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    result = []
    for folder in reversed(folders):
        secrets = os.path.join(folder, ".secrets")
        if chosen:
            for name in chosen:
                for candidate in (name, name + ".env"):
                    p = os.path.join(secrets, candidate)
                    if os.path.isfile(p):
                        result.append(p)
                        break
            continue
        for name in (".env", ".env.local"):
            p = os.path.join(folder, name)
            if os.path.isfile(p):
                result.append(p)
        if os.path.isdir(secrets):
            for name in sorted(os.listdir(secrets)):
                if name.endswith(".env"):
                    result.append(os.path.join(secrets, name))
    return result


def file_candidates(given):
    """For a relative file that was not found, look for the same path in the main
    repository (when inside a git worktree) and in parent folders."""
    if os.path.isabs(os.path.expanduser(given)):
        return []
    bases = []
    try:
        p = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, text=True, timeout=5)
        common = os.path.normpath(p.stdout.strip()) if p.returncode == 0 else ""
        if common and os.path.basename(common) == ".git":
            bases.append(os.path.dirname(common))
    except Exception:
        pass
    path, home = os.getcwd(), _home()
    while True:
        bases.append(path)
        if same_path(path, home) or os.path.dirname(path) == path:
            break
        path = os.path.dirname(path)
    result = []
    for base in bases:
        candidate = os.path.normpath(os.path.join(base, given))
        if os.path.isfile(candidate) and candidate not in result:
            result.append(candidate)
    return result[:3]


def name_from_file(path):
    name = os.path.basename(path)
    name = re.sub(r"^\.+", "", name)
    name = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").upper()
    return name if re.match(r"^[A-Z_]", name) else "_" + name


def read_file(path, single_name=None):
    """(values, comments, warning). values: {name: value}. Values are never printed."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        return {}, [], "could not be read (%s)" % e.strerror
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        # UTF-16 with a byte order mark: what Windows PowerShell 5 writes with `>` or Out-File
        try:
            raw = raw.decode("utf-16").encode("utf-8")
        except UnicodeDecodeError:
            return {}, [], "looks like UTF-16 but could not be decoded, skipped"
    if raw.startswith(b"\x00GITCRYPT") or raw.lstrip()[:8] in (b"U2FsdGVk", b"Salted__"):
        return {}, [], "is still encrypted (not decrypted), skipped"
    if b"\x00" in raw[:4096]:
        return {}, [], "is not text (binary file), skipped"
    text = raw.decode("utf-8-sig", "replace")
    values, comments, others = {}, [], []
    for line in text.splitlines():
        if not line.strip():
            continue
        if line.lstrip().startswith("#"):
            comments.append(line.strip())
            continue
        m = LINE.match(line)
        if not m:
            others.append(line)
            continue
        name, value = m.group(1), m.group(2)
        q = re.match(r"""^(["'])(.*?)\1\s*(?:#.*)?$""", value)
        if q:
            value = q.group(2)
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        values[name] = value
    if not values:
        content = [s for s in others if s.strip()]
        if len(content) == 1:
            values[single_name or name_from_file(path)] = content[0].strip()
        elif content:
            hint = ""
            if any(re.match(r"^\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_-]*-[A-Za-z0-9_-]*\s*=", s) for s in content):
                hint = " (a name contains a dash; names may only use letters, digits and underscore: NAME_TWO=...)"
            elif any(re.match(r"^\s*[A-Za-z_][\w-]*\s*:", s) for s in content):
                hint = " (NAME: value is not read; write NAME=value)"
            return {}, comments, "is not in NAME=value form and is not a single line, skipped" + hint
    return values, comments, None


def clean_comment(line, known):
    for v in sorted(known, key=len, reverse=True):
        if len(v) >= MIN_MASK_LEN:
            line = line.replace(v, "***")
    line = COMMENT_ASSIGN.sub(lambda m: m.group(1) + "***", line)
    return LONG_TOKEN.sub("***", line)


def masker(values):
    pairs = sorted(((v, k) for k, v in values.items() if len(v) >= MIN_MASK_LEN),
                   key=lambda x: -len(x[0]))
    if not pairs:
        return lambda b: b
    pattern = re.compile(b"|".join(re.escape(v.encode()) for v, _ in pairs))
    names = {}
    for v, k in pairs:
        names.setdefault(v.encode(), ("***%s***" % k).encode())
    return lambda b: pattern.sub(lambda m: names[m.group(0)], b)


def pump(source, target, mask):
    try:
        for line in iter(source.readline, b""):
            target.write(mask(line))
            target.flush()
    except (BrokenPipeError, OSError):
        # the reader went away (e.g. `| head`); keep draining so the child is not blocked
        try:
            for _ in iter(source.readline, b""):
                pass
        except Exception:
            pass
    finally:
        source.close()


def services():
    vault = vault_dir()
    if not os.path.isdir(vault):
        return []
    return sorted(n for n in os.listdir(vault) if os.path.isdir(os.path.join(vault, n)))


def read_clipboard():
    if sys.platform == "darwin":
        tries = [["pbpaste"]]
    elif WINDOWS:
        tries = [["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-Clipboard -Raw"]]
    else:
        tries = [["wl-paste", "-n"], ["xclip", "-o", "-selection", "clipboard"],
                 ["xsel", "--clipboard", "--output"]]
    for cmd in tries:
        exe = shutil.which(cmd[0])
        if not exe:
            continue
        try:
            p = subprocess.run([exe] + cmd[1:], capture_output=True, timeout=10)
        except Exception:
            continue
        if p.returncode == 0:
            return p.stdout.decode("utf-8", "replace")
    return None


def save(args):
    use_stdin = "--stdin" in args
    args = [a for a in args if a != "--stdin"]
    if len(args) not in (2, 3):
        return error(t('usage: keycourier --save SERVICE NAME ["what it is for"] [--stdin]',
                       'kullanım: anahtarla --kaydet SERVİS AD ["ne işe yaradığı"] [--stdin]'))
    service, name = args[0], args[1]
    note = args[2] if len(args) == 3 else ""
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*$", service):
        return error(t("service name may use letters, digits, dot, dash and underscore: %s",
                       "servis adında yalnız İngilizce harf, rakam, nokta, tire ve alt çizgi olabilir: %s")
                     % service)
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
        return error(t("key name may use letters, digits and underscore: %s",
                       "anahtar adında yalnız İngilizce harf, rakam ve alt çizgi olabilir: %s")
                     % name)
    if "\n" in note or "\r" in note:
        return error(t("the description must be a single line", "açıklama tek satır olmalı"))
    raw = sys.stdin.read() if use_stdin else read_clipboard()
    if raw is None:
        return error(t("could not read the clipboard (Linux needs wl-paste, xclip or xsel); "
                       "use --stdin instead",
                       "pano okunamadı (Linux'ta wl-paste, xclip ya da xsel gerekir); "
                       "yerine --stdin kullanabilirsin"))
    value = "".join(raw.split())
    if not value:
        return error(t("the clipboard is empty, copy the key first",
                       "pano boş, önce anahtarı kopyala") if not use_stdin else
                     t("nothing came on standard input", "standart girdiden bir şey gelmedi"))
    folder = os.path.join(vault_dir(), service)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    for d in (vault_dir(), folder):
        try:
            os.chmod(d, 0o700)
        except OSError:
            pass
    path = os.path.join(folder, "key.env")
    if not os.path.exists(path):
        legacy = os.path.join(folder, "anahtar.env")
        if os.path.exists(legacy):
            path = legacy
    lines = []
    if os.path.exists(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = [l.rstrip("\n") for l in f if not re.match(r"^\s*(?:export\s+)?%s\s*=" % re.escape(name), l)]
    if note and ("# " + note) not in lines:
        lines.append("# " + note)
    lines.append("%s=%s" % (name, value))
    tmp = path + ".new"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)
    print(t("saved: %s (%s, %d characters)", "kaydedildi: %s (%s, %d karakter)")
          % (path, name, len(value)))
    return 0


def service_files(svc):
    """Files of a vault service, or an error code when it does not exist or is empty."""
    vault = vault_dir()
    folder = os.path.join(vault, svc)
    if "/" in svc or "\\" in svc or svc.startswith(".") or not os.path.isdir(folder):
        have = services()
        near = difflib.get_close_matches(svc.lower(), have, n=3, cutoff=0.6)
        near += [n for n in have if len(svc) >= 3 and (svc.lower() in n or n in svc.lower())
                 and n not in near]
        hint = (" Did you mean: %s?" % ", ".join(near)) if near else ""
        return error("no such service: %s (%s).%s Available: %s"
                     % (svc, vault, hint, ", ".join(have) or "none"))
    found = [os.path.join(folder, n) for n in sorted(os.listdir(folder))
             if os.path.isfile(os.path.join(folder, n))]
    if not found:
        return error("service folder is empty: %s" % folder)
    return found


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    sources, names, override, listing = [], [], False, False
    i = 0
    while i < len(argv) and argv[i] != "--":
        a = ALIASES.get(argv[i], argv[i])
        if a == "-k" and (i + 1 >= len(argv) or argv[i + 1].startswith("-")):
            print("services (%s): %s" % (vault_dir(), ", ".join(services()) or "none"))
            return 0
        if a in ("-k", "-f", "-a", "-s"):
            if i + 1 >= len(argv):
                return error("%s needs a value" % a)
            if a == "-a":
                names.append(argv[i + 1])
            else:
                sources.append((a, argv[i + 1]))
            i += 2
            continue
        if a == "--report":
            return report(" ".join(argv[i + 1:]))
        if a == "--reports":
            days = argv[i + 1] if i + 1 < len(argv) else "7"
            return show_reports(int(days) if days.isdigit() else 7)
        if a == "--save":
            return save(argv[i + 1:])
        if a == "--setup":
            from keycourier.agents import setup
            return setup([SETUP_ALIASES.get(x, x) for x in argv[i + 1:]], vault_dir())
        if a == "--override":
            override = True
        elif a == "--list":
            listing = True
        elif a in ("-h", "--help"):
            print(__doc__)
            return 0
        else:
            return error("unknown option %s (put -- before the command; help: keycourier -h)" % a)
        i += 1
    command = argv[i + 1:] if i < len(argv) else []

    single_name = names[0].split("=", 1)[-1] if len(names) == 1 else None
    # -f, -k and -s are applied in the order given: a later one overrides an earlier one.
    paths = []
    for kind, item in sources:
        if kind == "-k":
            found = service_files(item)
            if isinstance(found, int):
                return found
        elif kind == "-s":
            found = auto_find([item])
            if not found:
                return error("not found under .secrets: %s" % item)
        else:
            full = os.path.abspath(os.path.expanduser(item))
            if not os.path.isfile(full):
                extra = ""
                candidates = file_candidates(item)
                if candidates:
                    extra = " Did you mean: %s" % ", ".join(candidates)
                return error("file not found: %s (looked for: %s, current folder: %s).%s"
                             % (item, full, os.getcwd(), extra))
            found = [full]
        paths.extend(found)
    if not sources:
        paths = auto_find([])

    values, source, infos = {}, {}, []
    for path in paths:
        found, comments, warning = read_file(path, single_name)
        infos.append((path, found, comments, warning))
        for k, v in found.items():
            values[k] = v
            source[k] = path
        if warning:
            log("WARNING", "%s %s" % (path, warning))
            if not listing:
                print("keycourier: %s %s" % (path, warning), file=sys.stderr)

    if listing or not command:
        if not paths:
            print("keycourier: no secret file found (give one with -f)")
        known = {v for _, found, _, _ in infos for v in found.values()}
        for path, found, comments, warning in infos:
            print("== %s" % path)
            if warning:
                print("   (%s)" % warning)
            for k in found:
                mark = "" if source.get(k) == path else "  (overridden by a later file)"
                print("   %s%s" % (k, mark))
            for c in comments:
                print("   " + clean_comment(c, known))
        if not command and not listing:
            print("\nno command given: keycourier [-f FILE] [-a NAME] -- <command>")
            return 2
        return 0

    if names:
        pairs = [(n.split("=", 1) if "=" in n else (n, n)) for n in names]
        missing = [k for _, k in pairs if k not in values]
        if missing:
            have = ", ".join(sorted(values)) or "(no names)"
            example = "-a %s=<name in the file>" % missing[0]
            return error("name(s) not in the files: %s. Names in the files: %s. "
                         "If the program expects another name, give it with %s."
                         % (", ".join(missing), have, example))
        values = {target: values[k] for target, k in pairs}
    if not values:
        return error("no key to give (see the names with --list)")

    env = dict(os.environ)

    def env_key(name):
        # Windows environment names are case-insensitive (Path == PATH)
        if WINDOWS:
            return next((e for e in env if e.upper() == name.upper()), None)
        return name if name in env else None

    for k, v in values.items():
        existing = env_key(k)
        if existing is None:
            env[k] = v
        elif override:
            del env[existing]
            env[k] = v
    mask = masker({k: v for k, v in values.items() if env.get(env_key(k) or k) == v})
    exe = shutil.which(command[0], path=env.get(env_key("PATH") or "PATH")) or (command[0] if os.path.isfile(command[0]) else None)
    if not exe:
        return error("command not found: %s" % command[0], 127)
    try:
        p = subprocess.Popen([exe] + command[1:], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as e:
        return error("could not start %s: %s" % (command[0], e.strerror), 126)
    threads = [threading.Thread(target=pump, args=(p.stdout, sys.stdout.buffer, mask)),
               threading.Thread(target=pump, args=(p.stderr, sys.stderr.buffer, mask))]
    for t in threads:
        t.start()
    interrupted = False
    try:
        code = p.wait()
    except KeyboardInterrupt:
        interrupted = True
        p.terminate()
        try:
            code = p.wait(timeout=5)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            p.kill()
            code = p.wait()
    for t in threads:
        t.join()
    if interrupted:
        return 130
    return 128 - code if code < 0 else code


def run():
    sys.exit(main())


def run_save():
    sys.exit(main(["--save"] + sys.argv[1:]))


if __name__ == "__main__":
    run()
