# Threat model

What GovShield protects, against whom, and what it does not. Written from what the code does
today (ChatGPT in Chrome, one local service). It is a description, not a certification: nothing
here claims compliance with any regulation.

## What is protected

Personal values in what a person sends to an AI chat: typed messages and uploaded files (text,
CSV, XLSX, PDF, pictures). A value is found, then replaced before the request leaves the page:
removed for good (card, CVV, expiry, passwords), or swapped for a token that the reply brings
back (names, phone numbers, national IDs, emails, and so on). The table of what happens to each
value is in the README.

## Against whom

- **The AI provider and anything that stores the conversation.** They receive the masked
  message and the masked file, never the original values.
- **A person reading the stored conversation later.** It shows tokens, or markers such as
  `[[SECRET_REMOVED]]`, not the values.

## What it does not protect against

- **The browser page itself.** The reply is restored in the page, so after a restore the real
  values are in the page's memory and on the screen. They are not sent back to the provider,
  but the page and any other extension can read them.
- **A send path the extension does not cover.** Only the ChatGPT endpoints listed in
  `browser-extension/spike/README.md` are wired. Another site, another chat feature, voice,
  or a desktop or mobile app sends data untouched.
- **A value the detectors miss.** Detection is pattern, name-list and model based. A name the
  models do not tag, a value with no recognisable shape, or a number in an unrecognised table
  column can go through.
- **OCR misses.** A picture is read by OCR; a value it misreads and does not flag can stay
  visible. Text the OCR cannot read at all is covered or the picture is refused, but this is
  best effort.
- **Faces and photos.** The picture engine reads and covers text only. A photo on an ID card or
  any other picture (a face, a signature, a fingerprint) is not detected and reaches the AI
  provider as it is. Biometric data is not protected. Do not upload pictures of people that you
  would not show the provider.
- **Pages the engine refuses.** A page with a lot of unreadable content, or text that is still
  readable after covering, is refused, not guessed at. Faint background patterns (guilloche,
  waves) are ignored, strong unread ink is covered. A scan of several cards on one page can
  still be refused; upload each side as its own picture.
- **Malware or another user on the same computer.** The service keeps the token map in memory
  and listens on loopback only, but anything running as the same user can talk to it.
- **A weak local token.** The shared token between the extension and the service is a
  placeholder (`dev-local-token`) in the repository. It is for test runs, not for real use.
- **A file or message the user pastes elsewhere by hand.** Out of scope.

## Design rules that limit the damage

- **Fail closed.** If the engine cannot be sure, or the service is down, or the answer comes
  too late, nothing is sent.
- **Secrets are never stored or restored.** A plain password or key is removed; a private key
  or cloud key stops the whole message or file.
- **Cards, CVV and expiry are never stored or restored**, in text, files and pictures.
- **Local only.** The engine and the token map run on the person's machine. Nothing is sent to a
  third party to find values; name models are pinned to exact commits and run offline.
- **Errors carry no values.** Refusal reasons and logs name a type or a count, not the value.

## Questions on tables (Phase 2)

A person asks a question about a table; a language model writes a calculation plan; the plan runs
on this computer against the original table; the answer is shown after the output guard.

**What leaves the computer:** column aliases (`col_1`...), column kinds, a header as a "safe
label" only when `detect()` finds nothing in it and the column is not an identifier or a secret,
and the question after `detect()` (values replaced by placeholders). Rows never leave. The real
header names are shown on the local screen only.

**What stops it:**
- Identifier and secret columns are never sent and never computed on (count, filter, group, sort).
- A secret in any cell or header blocks the whole file; a secret in the question blocks the question
  (it is not replaced by a placeholder, so no copy is kept to restore).
- A wrong or hostile plan is rejected by the validator (unknown operation, extra field, blocked
  column, size limits). The user sees the plan and approves it before it runs. An LLM that obeys a
  prompt injection still cannot get identifiers or rows, because the checks do not depend on what
  the model says (`tests/test_agent_integration.py`).
- The output guard hides groups smaller than the minimum (default 5), single cells built on too few
  values, and min/max by default (they equal one person's value in a small group).
- **Differencing:** two answers whose row sets are nested and differ by fewer than the minimum
  would reveal that small group by subtraction. The session keeps the row sets that were shown and
  refuses the second question. State is in memory only and is cleared with the session.

**What it does not protect against:**
- A column kind the classifier gets wrong. Low-confidence columns are listed for the person to
  confirm; a wrong confirmation is the person's.
- A header that is itself a sensitive value but looks harmless to `detect()` (it is sent as a label).
- Differencing across different splits (department x city) or by adding three or more answers. Only
  nested pairs are caught. An attacker with a long session can still narrow things down.
- A value in the question that is not an exact table value (a typo or an abbreviation) is not
  replaced with a placeholder; it is sent if `detect()` does not flag it.
- The model provider sees the question, the aliases, the kinds and the safe labels.
- Averages over small but allowed groups (the minimum is a count, not a privacy guarantee).

## Open items

- Aligning the picture rules with the text rules for every type (date of birth in a picture is
  a black box today).
- A real token per device instead of the shared placeholder.
- Covering large photo regions (faces) on pictures, with one compact black box.
- claude.ai and other sites.

## Decisions

## Decision: Kunya (أم/أبو + name) is treated as a full personal name
The whole phrase is masked, since "Umm Mohamed" identifies a person as much as a full name.
