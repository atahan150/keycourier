# keycourier

*[Türkçe](README.tr.md)*

Let an AI coding agent **use** your API keys without **seeing** them.

You run Claude Code, Codex, Gemini CLI or a similar agent and it needs a key to
call an API, deploy, or run a script. You don't want the key in the chat, in the
agent's logs, or in a commit. `keycourier` carries the key from the file to the
program, past the agent:

```sh
keycourier -f ~/project/.env -a OPENAI_API_KEY -- python script.py
```

- The agent only ever sees key **names**, never values (`--list`).
- Only the key you name is handed to the program, as an environment variable.
- If the program prints the value, the output shows `***OPENAI_API_KEY***`.
- Mistakes (wrong name, missing file) come back with a hint the agent can act on,
  and are logged so you can see later where agents got stuck.

It is a small Python package with no dependencies. We wrote it for our own
machines and use it every day. It is shared as is: no support promise, but
issues and pull requests are welcome.

## Install

Needs Python 3.10 or newer.

```sh
pipx install git+https://github.com/atahan150/keycourier
# or: pip install --user git+https://github.com/atahan150/keycourier
```

Used daily on Linux. macOS and Windows pass the automated tests on every change
but have seen little real use; reports are welcome.

## Use

```sh
keycourier -f .env --list                    # names and comments, no values
keycourier -f .env -a API_KEY -- npm run deploy
keycourier -f .env -a GOOGLE_API_KEY=GEMINI_API_KEY -- gemini   # rename for the program
keycourier -- ./run.sh                        # finds .env, .env.local, .secrets/*.env itself
```

### A shared vault for keys you use everywhere

Keys that are not tied to one project live in a vault folder, one folder per
service: `~/.config/keycourier/vault/<service>/` (Windows:
`%APPDATA%\keycourier\vault\`, or set `KEYCOURIER_VAULT`).

```sh
keycourier --save openai OPENAI_API_KEY "personal account"   # reads the clipboard
keycourier -k                                                # list services
keycourier -k openai --list
keycourier -k openai -a OPENAI_API_KEY -- python script.py
```

The value is read from the clipboard so it never has to be pasted into a chat
or typed on a command line. Use `--stdin` to pipe it in instead.

A JSON key file, such as a Google service-account key, can be put in a service
folder as it is. It is given as one value named after the file
(`service-account.json` -> `SERVICE_ACCOUNT_JSON`), and its fields (the private
key...) are masked in the output too. The program receives the JSON text, not a
file path, so load it from the variable (in Python:
`Credentials.from_service_account_info(json.loads(os.environ["SERVICE_ACCOUNT_JSON"]))`);
`GOOGLE_APPLICATION_CREDENTIALS` expects a path and will not work with it.

To add a key to a project's own file instead of the vault:

```sh
keycourier --save --file ~/project/.env STRIPE_KEY "test account"
```

Other lines in the file stay as they are. If the key would reach git in plain
text (the file is not ignored by git and not encrypted on commit by a filter
such as transcrypt or git-crypt), it is still saved but you get a warning. It
refuses a file that is still locked (encrypted) or managed by sops.

If the name already has a different value, nothing is changed. You see the old
and new value's length and a short fingerprint, so you can tell whether they
are the same key without seeing it. Add `--overwrite` to replace it.

### Problem reports

```sh
keycourier --report "tried X with key Y, got 401"   # logged; desktop notification on Linux/macOS
keycourier --reports 30                             # last 30 days of reports and errors
```

Log file: `~/.local/share/keycourier.log` (Windows: `%LOCALAPPDATA%\keycourier\`,
or set `KEYCOURIER_LOG`).

Full reference: `keycourier -h`.

## Updating

```sh
pipx install --force git+https://github.com/atahan150/keycourier
keycourier --setup
```

The second command matters: updating the package does not update the rule and
the skill your agents read, `--setup` refreshes them (settings already in place
are kept). `keycourier --version` shows what is installed. To hear about new
versions, use **Watch → Custom → Releases** on GitHub.

## Telling your agents

Your agent has to know the tool exists, otherwise it keeps opening `.env` files.
One command does it:

```sh
keycourier --setup
```

It looks for Claude Code, Codex and Gemini / Antigravity on the computer, shows
exactly what it will change, and changes it only after you say yes:

1. A short always-on rule in each agent's global instruction file
   (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, `~/.gemini/GEMINI.md`).
2. The keycourier skill (the detailed how-to) in `~/.agents/skills/` and
   `~/.claude/skills/`. Skills are only read when the agent thinks they are
   relevant, which is why the short rule in step 1 is also needed.
3. For Claude Code, rules in `~/.claude/settings.json` that block reading
   `.env`, `.env.local`, `.env.production` and the other usual secret files,
   `.secrets/` and the vault. Example files (`.env.example`, `.env.sample`,
   `.env.template`) stay readable. A backup copy of the settings is
   made first. Codex and Gemini have no simple equivalent; for them the rule and
   the skill are the protection.

`keycourier --setup --remove` takes all of it back out (rules you had before stay).
Use `--yes` to skip the question in scripts.

The skill is also in this repository under `skills/keycourier/` if you manage
skills another way.

## What it does not protect against

Be clear about the limits:

- The key is in the program's environment. An agent that **deliberately**
  writes a command to transform and print it (reverse it, split it, encode it,
  write it to a file) can get it. Masking stops accidental leaks, not a
  determined attempt. The rule in the agent's instructions is the real fence.
- Claude Code's read block covers its file-reading tool; an agent could still try
  `cat .env` through the shell. The rule is what stops that.
- The block lists the usual secret file names. A secret file with an unusual
  name (say `.env.backup`) is only covered by the rule, not by the block.
- Values shorter than 6 characters are not masked (too common to replace safely).
- On Windows, file permissions on the vault are not restricted by the tool.

If you need a hard guarantee, look at tools where the key never enters the
agent's process at all, for example a proxy that injects credentials into
outgoing requests ([Infisical Agent Vault](https://github.com/Infisical/agent-vault)),
or at [Varlock](https://github.com/dmno-dev/varlock) and
[1Password `op run`](https://developer.1password.com/docs/cli/reference/commands/run/)
for team setups. `keycourier` aims to be small, readable in one sitting, and good
at telling an agent what went wrong.

## Turkish

The tool started life in Turkish as `anahtarla` ("give the key"). That name is
installed too and is the same command, `anahtarla-kaydet` is the same as
`keycourier-save`, and the Turkish option names work: `--liste`, `--ez`,
`--bildir`, `--bildirimler`, `--kaydet` (with `--dosya`, `--uzerine-yaz`),
`--kur` (with `--evet`, `--kaldir`), `--surum`.

Messages meant for a person (setup, saving a key) are shown in Turkish when the
computer's language is Turkish. Messages meant for the agent stay in English.
Set `KEYCOURIER_LANG=en` or `KEYCOURIER_LANG=tr` to choose.

## License

MIT
