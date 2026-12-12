# GovShield spike v4.1 - restore on the way back

v4.1 keeps everything v3 proved (mask before send, edited body accepted, upload rewrite with
`file_size` fixed, BLOCKME fail-closed) and restores the reply: `[[PERSON_TEST]]` reaches the page as
the original text, `PINEAPPLE`.

v4 missed it on the live run because the reply text does not arrive only as patch appends. v4.1 reads
both shapes the stream actually uses.

## Files

| File | What it is |
| --- | --- |
| `manifest.json` | unchanged from v3, no new permissions, still one MAIN-world content script |
| `probe-main.js` | v4.1 drop-in replacement for your v3 file |
| `selftest.html` | the self-test page, open it from disk |
| `selftest.js` | the self-test cases; it calls the real code in `probe-main.js`, it does not copy it |
| `run-selftest-node.js` | optional: the same cases under Node, if you want to check without Chrome |

All files stay in one folder, next to `manifest.json`.

## The two shapes the reply arrives in

Both were captured from the live run and both write to the same path,
`/message/content/parts/0`, which is why a token split between them still joins.

1. A message-object delta, with no `p` and often no `o`. The text is inside the message:

   `{"v":{"message":{ ... "content":{"content_type":"text","parts":["[["]}, ... }},"c":3}`

   The first one in the stream is an add at the root: `{"p":"","o":"add","v":{"message":{...}}}` with
   an empty first part.

2. A patch list, where the outer object has `o:"patch"` and a `v` array (the finishing patches have
   the `v` array and no `o` at all):

   `{"o":"patch","v":[{"p":"/message/content/parts/0","o":"append","v":"PERSON_TEST]]"}, ...]}`

The rest of the stream is not reply text: `event: delta_encoding` with `data: "v1"`, a token event, a
moderation event and `message_marker` events. They pass through untouched. The one exception is the
server's echo of the user's own message (`input_message.content.parts`), which carries the masked text:
it is restored too, so the page never shows the token back to the person who typed the original.

## Reload the extension

1. `chrome://extensions` -> Developer mode on -> **Load unpacked** -> pick the folder (first time only).
2. After any edit to `probe-main.js`, click the **Reload** (circular arrow) button on the GovShield card.
3. **Refresh the chatgpt.com tab.** The content script only injects on page load, so reloading the
   extension alone leaves the old script running in the open tab.

## What to type

- `PINEAPPLE` anywhere in a message: it leaves as `[[PERSON_TEST]]` and the reply shows `PINEAPPLE`.
- `BLOCKME` in a message: the send fails client side, nothing leaves the browser.
- Upload a `.txt` file containing `PINEAPPLE`: the upload body is rewritten and the size is corrected
  in `claim_and_finish`. A reply that quotes the file comes back restored too.

Use a separate Chrome profile, a test account and fake text only.

## Console on a successful restore

```
[GovShield spike] v4.1 loaded (observation + test hooks + streamed restore)
[GovShield spike] fetch POST chatgpt.com/backend-api/f/conversation {"json":{...}}
[GovShield spike] TEST HOOK: replaced 1 part(s), adjusted 0 attachment size(s)
[GovShield spike] response 200 text/event-stream; charset=utf-8
[GovShield spike] restore: response body wrapped, 1 token(s) in this request's map
[GovShield spike] sse event: delta_encoding "string(2)"
[GovShield spike] sse event:- {"type":"string(13)","input_message":{...}}
[GovShield spike] restore: rewrote 1 patch value(s)
[GovShield spike] sse event: delta {"v":{"message":{...}}}
[GovShield spike] restore: rewrote 1 patch value(s)
[GovShield spike] sse event: delta {"o":"string(5)","v":{"array(3)":[...]}}
[GovShield spike] restore: rewrote 1 patch value(s)
```

and the reply bubble shows `PINEAPPLE`, not `[[PERSON_TEST]]`. Three rewrites is the normal count here:
the echo of your own message, the message delta carrying `[[` (its tail is held back), and the patch
that completes it.

Reading the lines:

- No `restore: response body wrapped` line means the request had no token in its map (no `PINEAPPLE`
  typed, no upload) or the response was not `text/event-stream`. Nothing was touched.
- `wrapped` but no `rewrote` line means the token never appeared in the stream in a shape the engine
  recognises. That is what v4 did: it only looked at patch appends, so the `[[` in the message delta
  went past it.
- `restore: internal error` would mean the transform gave up and passed the rest of the stream
  through untouched, so the page keeps working and you see the raw token.

## Run the self-test page

Double-click `selftest.html` (it opens as `file:///...` in Chrome). Keep it in the same folder as
`probe-main.js` and `selftest.js`; it loads them with plain `<script>` tags, no server, no build, no npm.

You should see a green **PASS - 41 of 41 cases passed**, a replay panel showing the reply from the
live run ending as `"PINEAPPLE"`, and one row per case. A red row prints the expected and the actual
text. Optional, without Chrome: `node run-selftest-node.js` prints the same 41 cases.

The 41 cases cover: the token inside one event; split across two byte chunks (and at every possible
byte split of one event); two tokens in one event; the token in more than one patch; split across two
and three events; a nested `o:"patch"` list; a full-value `o:"replace"`; the real captured sequence
whole and fed in 3-byte chunks; the non-text events coming through untouched; a message-object delta
carrying the whole token, text around it, a non-string part, and the token split across two message
deltas; a patch list with no `o` at all; a second content part; a non-string patch value; malformed
JSON passed through; `data: [DONE]`; byte-identical output when there is no token (with and without
message deltas); CRLF framing; Arabic and emoji split at awkward byte boundaries; `$` and backslash in
the restored text; the held tail flushed at end of stream; two concurrent requests keeping separate
maps; plus three cases on the request side.

The fixtures are rebuilt from the console log of the live run. That log recorded shapes and string
lengths, not values, so the text-bearing events match the logged shapes and key order exactly, the
path strings are reconstructed from their logged lengths, and ids, timestamps and the non-text event
type names are placeholders of the logged length.

## What this spike does not cover

Only `PINEAPPLE` -> `[[PERSON_TEST]]`. A landline number, an address, an account number or any other
entity type is not part of this spike. The restore map accepts any number of `token -> original` pairs,
but only this one pair is wired up, and one fixed token is reused for every occurrence.

## Assumptions still open

Proved by the live log: the two shapes above, the `delta_encoding` event, `data: "v1"`, the patch list
with and without an outer `o`, the finishing patches, and that the text path is
`/message/content/parts/0`.

Still assumed:

- A message-object delta states the part's content (the page merges the message in) rather than
  adding to it. If the page instead appends the part, the only case that changes is a token split
  across two message deltas: the engine emits the restored word, and the page would show the earlier
  text plus the restored word either way. Nothing is lost, but I could not settle it from the log.
- That no other part of the stream carries reply text needing the token rewritten (a title, a
  `model_dil_v2` fallback, a metadata echo). Those are not rewritten, by design: only message content
  parts, the echoed input message, and patch `v` strings are.
- That the echo of the user's message is worth rewriting. It is the server's copy of what was sent, so
  restoring it can only make the page match what the person typed, but the log cannot show whether the
  page renders that bubble from the echo or from its own local copy. Rewriting it is harmless either way.
- That the held tail can be prepended to the next delta for the same path without the page noticing
  the extra patch. No synthetic patch is injected mid-stream; held tails are only flushed at the end
  of the stream, and only when a stream ends mid-token.

## Two behaviours worth knowing

- A token split across two deltas is held back until it completes, so the original word appears in one
  step rather than half-masked.
- The token map is built per request and each request gets its own transform state. The only thing
  shared between requests is the token learned from an uploaded file, because an upload is not tied to
  a chat request. With one fixed token that cannot collide; real masking should give each value its
  own token.
