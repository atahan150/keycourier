---
name: keycourier
description: Use whenever a command, script, deploy or API call needs an API key, token, password or anything from a .env / .env.local / .secrets file or a key vault. Gives the secret to the program without you seeing it. Never read secret files directly.
---

# keycourier: use secrets without seeing them

Secret files (`.env`, `.env.*`, `.secrets/`, `*.pem`, key folders) are never
read, printed, copied, grepped or `source`d, and secret values must not appear
in chat, logs, commits or files you write. When a program needs a secret, run it
through `keycourier`. Example files that hold no real values (`.env.example`,
`.env.sample`, `.env.template`) may be read normally.

## Steps

1. See which names exist (values are never shown):
   ```sh
   keycourier -f path/to/.env --list     # a project file
   keycourier --list                     # let it find .env, .env.local, .secrets/*.env
   keycourier -k                         # services in the shared vault
   keycourier -k SERVICE --list          # names in one service
   ```
2. Run the program with only the key it needs:
   ```sh
   keycourier -f path/to/.env -a API_KEY -- npm run deploy
   keycourier -k openai -a OPENAI_API_KEY -- python script.py
   ```
   Everything after `--` is the command. If the program expects another name:
   `-a EXPECTED_NAME=NAME_IN_FILE`.
3. In the output a value shows up as `***NAME***`. That means it worked; do not
   try to reveal it.

## Rules

- Do not write commands that print, transform, encode, copy or save a value
  (`printenv`, `echo $KEY`, `base64`, writing to a file...). Pass it to the
  program that needs it, nothing else.
- Never ask the owner to paste a key into the chat. To store a new key, ask the
  owner to copy it and run `keycourier --save SERVICE NAME "what it is for"`
  themselves (it reads the clipboard), or
  `keycourier --save --file path/to/.env NAME` to add it to a project file.
  If it says the name already has a different value, tell the owner; do not
  add `--overwrite` yourself.
- If a name or file is missing, read the error: it lists the names that exist
  and suggests close matches. Try that once.
- If it still does not work, report it before asking the owner (never include a
  value):
  ```sh
  keycourier --report "what you tried, what happened"
  ```
  Then continue with other work if you can, or tell the owner in plain words
  what you need.

Full reference: `keycourier -h`.
