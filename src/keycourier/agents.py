"""`keycourier --setup`: tell the AI agents on this computer to use keycourier.

Three layers, each shown to the user and written only after they agree:
  1. a short always-on rule in each agent's global instruction file,
  2. the keycourier skill (details, loaded when the agent needs a key),
  3. for Claude Code, settings rules that block reading secret files.
`keycourier --setup --remove` takes all of it back out.

Every file is checked BEFORE anything is written. A file that cannot be edited
safely (unreadable, not UTF-8, broken markers, unexpected settings format, a skill
that is not ours) is skipped with a note and never touched.
"""
import json
import os
import shutil
import sys
import time

from keycourier.cli import t

START = "<!-- keycourier:start -->"
END = "<!-- keycourier:end -->"
SKILL_MARK = "name: keycourier"
RULE = """%s
## Secrets
- Never read, print, copy, grep or `source` `.env`, `.env.*`, `.secrets/` or other
  key files (example files such as `.env.example` are fine). When a program needs
  a secret, run it through `keycourier` (see the keycourier skill, or `keycourier -h`).
%s
""" % (START, END)


def home():
    return os.path.expanduser("~")


def state_file():
    if os.name == "nt" and os.environ.get("APPDATA"):
        return os.path.join(os.environ["APPDATA"], "keycourier", "setup-state.json")
    return os.path.join(home(), ".config", "keycourier", "setup-state.json")


# ---------------------------------------------------------------- small file helpers

def read(path):
    """(text, problem). text is "" for a missing file. Never raises."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return "", None
    except OSError as e:
        return None, t("cannot be read (%s)", "okunamıyor (%s)") % (e.strerror or e)
    try:
        return raw.decode("utf-8-sig"), None
    except UnicodeDecodeError:
        return None, t("is not UTF-8 text", "UTF-8 metin değil")


def write(path, text, crlf=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = text.replace("\r\n", "\n")
    if crlf:
        text = text.replace("\n", "\r\n")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def backup(path):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst, n = "%s.keycourier-backup-%s" % (path, stamp), 1
    while os.path.exists(dst):
        n += 1
        dst = "%s.keycourier-backup-%s-%d" % (path, stamp, n)
    shutil.copy2(path, dst)
    return dst


def added_denies():
    """Deny rules --setup itself added (rules the user already had are kept on --remove)."""
    text, _ = read(state_file())
    try:
        data = json.loads(text) if text else {}
    except ValueError:
        return []
    rules = data.get("added_deny") if isinstance(data, dict) else None
    return [r for r in rules if isinstance(r, str)] if isinstance(rules, list) else []


def save_added_denies(rules):
    write(state_file(), json.dumps({"added_deny": sorted(set(rules))}, indent=2) + "\n")


# ---------------------------------------------------------------- what goes where

def deny_rules(vault):
    # Claude Code has no "except" for deny rules, so real secret files are listed one by
    # one; example files (.env.example, .env.sample, .env.template) stay readable.
    rules = ["Read(**/.env)", "Read(**/.env.local)", "Read(**/.env.*.local)"]
    rules += ["Read(**/.env.%s)" % e for e in ("production", "prod", "development", "dev",
                                               "staging", "test", "preview")]
    rules.append("Read(**/.secrets/**)")
    note = None
    vault = os.path.abspath(vault)
    try:
        rel = os.path.relpath(vault, home())
    except ValueError:  # Windows: another drive
        rel = None
    if rel and rel != "." and not rel.startswith(".."):
        rules.append("Read(~/%s/**)" % rel.replace(os.sep, "/"))
    elif rel != "." and os.name != "nt":
        rules.append("Read(/%s/**)" % vault)  # Claude Code: //path is an absolute path
    else:
        note = t("the vault folder %s is not blocked by a setting",
                 "anahtar klasörü %s bir ayarla engellenmedi") % vault
    return rules, note


def _unique(paths):
    seen, out = set(), []
    for p in paths:
        real = os.path.realpath(p)
        if real not in seen:
            seen.add(real)
            out.append(p)
    return out


def targets():
    h = home()
    agents = [("Claude Code", ".claude", "CLAUDE.md"), ("Codex", ".codex", "AGENTS.md"),
              ("Gemini / Antigravity", ".gemini", "GEMINI.md")]
    found = [(n, os.path.join(h, d), f) for n, d, f in agents if os.path.isdir(os.path.join(h, d))]
    rules = _unique([os.path.join(d, f) for _, d, f in found])
    has_claude = os.path.isdir(os.path.join(h, ".claude"))
    skills = [os.path.join(h, ".agents", "skills", "keycourier", "SKILL.md")]
    if has_claude:
        skills.append(os.path.join(h, ".claude", "skills", "keycourier", "SKILL.md"))
    settings = os.path.join(h, ".claude", "settings.json") if has_claude else None
    return [n for n, _, _ in found], rules, _unique(skills), settings


def markers(text):
    """'none', 'one' (exactly one well-formed block) or 'broken'."""
    s, e = text.count(START), text.count(END)
    if s == 0 and e == 0:
        return "none"
    if s == 1 and e == 1 and text.index(START) < text.index(END):
        return "one"
    return "broken"


def strip_block(text):
    """Remove the single well-formed block (callers check markers() == 'one')."""
    text = text.replace("\r\n", "\n")
    a = text.index(START)
    b = text.index(END) + len(END)
    before = text[:a].rstrip("\n")
    after = text[b:].lstrip("\n")
    if before and after:
        return before + "\n\n" + after
    return (before + "\n") if before else after


def load_settings(path):
    """(data, problem). data is None when the file must not be edited."""
    text, problem = read(path)
    if text is None:
        return None, problem
    if not text.strip():
        return {}, None
    try:
        data = json.loads(text)
    except ValueError:
        return None, t("it is not plain JSON (comments?), so it is left alone",
                       "düz JSON değil (yorum satırı olabilir), dokunulmadı")
    if not isinstance(data, dict):
        return None, t("unexpected format, left alone", "beklenmeyen biçim, dokunulmadı")
    perms = data.get("permissions", {})
    if not isinstance(perms, dict):
        return None, t("unexpected \"permissions\" format, left alone",
                       "\"permissions\" bölümü beklenmeyen biçimde, dokunulmadı")
    deny = perms.get("deny", [])
    if not isinstance(deny, list) or not all(isinstance(r, str) for r in deny):
        return None, t("unexpected \"permissions.deny\" format, left alone",
                       "\"permissions.deny\" bölümü beklenmeyen biçimde, dokunulmadı")
    return data, None


def confirm(yes):
    if yes:
        return True
    if not sys.stdin.isatty():
        print(t("\nNothing changed. Run again with --yes to apply, or run it in a terminal.",
                "\nHiçbir şey değişmedi. Uygulamak için --evet ile ya da bir terminalde çalıştır."))
        return False
    try:
        answer = input(t("\nApply these changes? [y/N] ",
                         "\nBu değişiklikler yapılsın mı? [e/H] ")).strip().lower()
    except (EOFError, KeyboardInterrupt):
        answer = ""
        print()
    if answer not in ("y", "yes", "e", "evet"):
        print(t("Nothing changed.", "Hiçbir şey değişmedi."))
        return False
    return True


def shown(path):
    real = os.path.realpath(path)
    return path if real == os.path.abspath(path) else "%s (-> %s)" % (path, real)


def skill_text():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "SKILL.md"),
              encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- setup / remove

def setup(args, vault):
    yes = "--yes" in args or "-y" in args
    remove = "--remove" in args
    unknown = [a for a in args if a not in ("--yes", "-y", "--remove")]
    if unknown:
        print(t("keycourier: unknown option for --setup: %s",
                "keycourier: --kur için bilinmeyen seçenek: %s") % " ".join(unknown), file=sys.stderr)
        return 2
    found, rule_files, skill_files, settings = targets()
    if remove:
        return _remove(rule_files, skill_files, settings, yes)

    denies, vault_note = deny_rules(vault)
    skill = skill_text()
    rule_plan, skip = [], []
    for p in rule_files:
        text, problem = read(p)
        if text is not None and markers(text) == "broken":
            problem = t("has a broken or repeated keycourier marker; fix it by hand",
                        "keycourier işareti bozuk ya da iki kez var; elle düzelt")
        if problem:
            skip.append((p, problem))
        else:
            rule_plan.append((p, text))
    skill_plan = []
    for p in skill_files:
        text, problem = read(p)
        if text and SKILL_MARK not in text:
            problem = t("a different skill already lives there", "orada başka bir beceri var")
        if problem:
            skip.append((p, problem))
        else:
            skill_plan.append(p)
    data, settings_problem = load_settings(settings) if settings else (None, None)
    new_denies = []
    if data is not None:
        have = data.get("permissions", {}).get("deny", [])
        new_denies = [r for r in denies if r not in have]

    print(t("keycourier --setup will make your AI agents use keycourier instead of reading "
            "secret files.\n",
            "Kurulum, yapay zekâ ajanlarının gizli dosyaları okumak yerine keycourier "
            "(anahtarla) kullanmasını sağlar.\n"))
    print(t("Agents found: %s", "Bulunan ajanlar: %s") % (", ".join(found) or t("none", "yok")))
    print(t("\n1. Add this short rule to:", "\n1. Şu dosyalara bu kısa kural eklenecek:"))
    for p, text in rule_plan:
        print("     %s%s" % (shown(p), t("  (already there, will be refreshed)",
                                         "  (zaten var, yenilenecek)")
                             if markers(text) == "one" else ""))
    if not rule_files:
        print(t("     (no agent instruction file found; paste the rule below into yours)",
                "     (ajan talimat dosyası bulunamadı; aşağıdaki kuralı kendi dosyana yapıştır)"))
    print("\n" + "\n".join("     | " + l for l in RULE.strip().splitlines()))
    print(t("\n2. Install the keycourier skill (the detailed how-to) at:",
            "\n2. keycourier becerisi (ayrıntılı kullanım) şuraya kurulacak:"))
    for p in skill_plan:
        print("     " + shown(p))
    if settings:
        print(t("\n3. Claude Code: block reading secret files in %s",
                "\n3. Claude Code: gizli dosyaları okuma engeli şuraya yazılacak: %s") % settings)
        if data is None:
            print(t("     skipped: %s. Add these to permissions.deny yourself:",
                    "     atlandı: %s. Bunları permissions.deny bölümüne kendin ekle:")
                  % settings_problem)
            for r in denies:
                print("       " + r)
        elif new_denies:
            print(t("     (a backup copy is made first) adding to permissions.deny:",
                    "     (önce yedeği alınır) permissions.deny bölümüne eklenecekler:"))
            for r in new_denies:
                print("       " + r)
        else:
            print(t("     already in place, nothing to add", "     zaten var, eklenecek bir şey yok"))
        if vault_note:
            print(t("     note: ", "     not: ") + vault_note)
    for p, why in skip:
        print(t("\nSkipped, not touched: %s: %s", "\nAtlandı, dokunulmadı: %s: %s") % (p, why))
    print(t("\nCodex and Gemini have no simple setting for this; for them the rule and the "
            "skill are the protection.",
            "\nCodex ve Gemini'de bunun için basit bir ayar yok; onları kural ve beceri korur."))
    print(t("Undo any time with: keycourier --setup --remove",
            "İstediğin zaman geri almak için: anahtarla --kur --kaldir"))
    if not confirm(yes):
        return 1

    for p, text in rule_plan:
        crlf = "\r\n" in text
        if markers(text) == "one":
            text = strip_block(text)
        text = text.replace("\r\n", "\n")
        write(p, (text.rstrip("\n") + "\n\n" if text.strip() else "") + RULE, crlf)
    for p in skill_plan:
        write(p, skill)
    if new_denies:
        saved = backup(settings) if os.path.exists(settings) else None
        data.setdefault("permissions", {}).setdefault("deny", []).extend(new_denies)
        write(settings, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        save_added_denies(added_denies() + new_denies)
        if saved:
            print(t("Backup of your Claude Code settings: %s",
                    "Claude Code ayarlarının yedeği: %s") % saved)
    print(t("Done. Start a new agent session so it picks up the rule.",
            "Tamam. Kuralın devreye girmesi için ajanda yeni bir oturum aç."))
    return 0


def _remove(rule_files, skill_files, settings, yes):
    actions, notes, rule_plan, skill_plan = [], [], [], []
    for p in rule_files:
        text, problem = read(p)
        if text is None:
            notes.append(t("%s %s, not touched", "%s %s, dokunulmadı") % (p, problem))
        elif markers(text) == "one":
            rule_plan.append((p, text))
            actions.append(t("remove the keycourier rule from %s",
                             "%s içinden keycourier kuralını kaldır") % shown(p))
        elif markers(text) == "broken":
            notes.append(t("%s has a broken keycourier marker; remove it by hand",
                           "%s içindeki keycourier işareti bozuk; elle kaldır") % p)
    for p in skill_files:
        text, _ = read(p)
        if text and SKILL_MARK in text:
            skill_plan.append(p)
            actions.append(t("delete %s", "%s dosyasını sil") % shown(p))
    ours = added_denies()
    data, problem = load_settings(settings) if settings else (None, None)
    present = []
    if data is not None:
        present = [r for r in ours if r in data.get("permissions", {}).get("deny", [])]
        if present:
            actions.append(t("remove the %d read-block rule(s) it added from %s",
                             "%d okuma engeli kuralını %s içinden kaldır")
                           % (len(present), settings))
    elif settings and ours:
        notes.append(t("%s: %s; remove these from permissions.deny yourself: %s",
                       "%s: %s; bunları permissions.deny bölümünden kendin kaldır: %s")
                     % (settings, problem, ", ".join(ours)))
    for n in notes:
        print(t("Note: ", "Not: ") + n)
    if not actions:
        print(t("Nothing to remove.", "Kaldırılacak bir şey yok."))
        return 0
    print(t("keycourier --setup --remove will:", "Kaldırma şunları yapacak:"))
    for a in actions:
        print("  " + a)
    if not confirm(yes):
        return 1
    for p, text in rule_plan:
        write(p, strip_block(text), "\r\n" in text)
    for p in skill_plan:
        os.remove(p)
        try:
            os.rmdir(os.path.dirname(p))
        except OSError:
            pass
    if present:
        backup(settings)
        data["permissions"]["deny"] = [r for r in data["permissions"]["deny"] if r not in present]
        write(settings, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    if data is not None:
        try:
            os.remove(state_file())
        except OSError:
            pass
    print(t("Removed.", "Kaldırıldı."))
    return 0
