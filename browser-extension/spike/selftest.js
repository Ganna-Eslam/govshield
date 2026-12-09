// GovShield spike v4.1 self-test cases. Runs the real restore engine: this file
// does not contain a copy of the transform, it calls window.GovShieldSpike,
// which probe-main.js publishes. Loaded by selftest.html in Chrome, and by
// run-selftest-node.js under Node with the same cases.
//
// The fixtures at the bottom are rebuilt from the console log of a live run
// (v4, 2026-12-08). The log recorded shapes and string lengths, not values, so:
//   - the text-bearing events (message-object delta, patch list, finishing
//     patches) match the logged shapes exactly, including every key and order;
//   - the path strings are reconstructed from their logged lengths
//     ("/message/content/parts/0" is 24 chars, "/message/status" 15, ...);
//   - ids, timestamps and the non-text event type names are plausible
//     placeholders of the logged length.
(() => {
  const ns = (typeof window !== "undefined" && window.GovShieldSpike) || null;
  const enc = new TextEncoder();
  const dec = new TextDecoder();
  const PATH = "/message/content/parts/0";
  const PATH2 = "/message/content/parts/1";
  const TOKEN = "[[PERSON_TEST]]";
  const MAP = new Map([[TOKEN, "PINEAPPLE"]]);

  function ev(value, path, op) {
    return "data: " + JSON.stringify({ p: path || PATH, o: op || "append", v: value }) + "\n\n";
  }

  function bytes(s) { return enc.encode(s); }

  function cut(b, at) { return [b.slice(0, at), b.slice(at)]; }

  async function runStream(restorer, chunks) {
    const rs = new ReadableStream({
      start(c) {
        for (const ch of chunks) c.enqueue(typeof ch === "string" ? bytes(ch) : ch);
        c.close();
      }
    });
    const reader = rs.pipeThrough(restorer).getReader();
    let text = "";
    for (;;) {
      const r = await reader.read();
      if (r.done) break;
      text += dec.decode(r.value, { stream: true });
    }
    text += dec.decode();
    return text;
  }

  function parseSse(text) {
    const events = [];
    for (const block of text.split(/\r?\n\r?\n/)) {
      if (!block) continue;
      const data = block.split(/\r?\n/)
        .filter((l) => l.startsWith("data:"))
        .map((l) => l.slice(5).replace(/^ /, ""))
        .join("\n");
      events.push(data);
    }
    return events;
  }

  // What the page would end up displaying, per path. Mirrors the two shapes the
  // real stream uses: a message object delta sets content parts, and a patch
  // with append/replace/add applies to a path.
  function visible(text) {
    const out = new Map();
    for (const data of parseSse(text)) {
      if (data === "[DONE]") continue;
      let obj;
      try { obj = JSON.parse(data); } catch (e) { continue; }
      apply(obj, out);
    }
    return out;
  }

  function apply(node, out) {
    if (Array.isArray(node)) { for (const n of node) apply(n, out); return; }
    if (!node || typeof node !== "object") return;
    const base = typeof node.p === "string" && node.p ? node.p : "";
    const wrapped = node.v && typeof node.v === "object" && !Array.isArray(node.v) ? node.v.message : null;
    const msg = wrapped || (!node.v && node.message) || null;
    if (msg && typeof msg === "object") {
      const parts = msg.content && Array.isArray(msg.content.parts) ? msg.content.parts : [];
      for (let i = 0; i < parts.length; i++) {
        if (typeof parts[i] === "string") out.set(base + "/message/content/parts/" + i, parts[i]);
      }
      return;
    }
    if (typeof node.p === "string" && typeof node.v === "string") {
      if (node.o === "append") out.set(node.p, (out.get(node.p) || "") + node.v);
      else if (node.o === "remove") out.delete(node.p);
      else out.set(node.p, node.v);
      return;
    }
    if (Array.isArray(node.v)) for (const n of node.v) apply(n, out);
  }

  // The parts array the last event carries, straight from the emitted bytes.
  function emittedParts(text) {
    const events = parseSse(text).filter((d) => d !== "[DONE]");
    if (!events.length) return null;
    let obj;
    try { obj = JSON.parse(events[events.length - 1]); } catch (e) { return null; }
    const msg = obj && obj.v && obj.v.message;
    return msg && msg.content && Array.isArray(msg.content.parts) ? msg.content.parts : null;
  }

  function show(s) {
    if (s === undefined) return "(path missing)";
    return JSON.stringify(s);
  }

  async function expectText(name, chunks, expected, map) {
    const out = await runStream(ns.createSseRestorer(map || MAP), chunks);
    const got = visible(out).get(PATH);
    const ok = got === expected;
    return { name, pass: ok, detail: ok ? "visible text " + show(got) : "expected " + show(expected) + " got " + show(got) };
  }

  const cases = [];
  function test(name, fn) { cases.push({ name, fn }); }

  // ---- fixtures from the live run -------------------------------------------

  function sse(eventName, payload) {
    return (eventName ? "event: " + eventName + "\n" : "") + "data: " + JSON.stringify(payload) + "\n\n";
  }

  // One assistant message object, with the field set the log showed.
  function assistantMessage(parts, over) {
    const m = {
      id: "68f0c1e2-4a6b-4f0e-9a1b-2c3d4e5f6a7b",
      author: { role: "assistant", name: null, metadata: {} },
      create_time: 1765207011.4,
      update_time: null,
      content: { content_type: "text", parts: parts },
      status: "in_progress",
      end_turn: null,
      weight: 1,
      metadata: {
        is_visually_hidden_from_conversation: false,
        turn_id: "b1c2d3e4-0000-4000-8000-000000000001",
        resolved_model_slug: "gpt-5",
        cot_version: "v1",
        request_id: "9f8e7d6c-0000-4000-8000-000000000002",
        message_type: "next",
        turn_exchange_id: "11223344-0000-4000-8000-000000000003",
        working_turn_id: "55667788-0000-4000-8000-000000000004",
        model_slug: "gpt-5",
        default_model_slug: "auto",
        parent_id: "99aabbcc-0000-4000-8000-000000000005",
        model_switcher_deny: []
      },
      recipient: "all",
      channel: "final"
    };
    return Object.assign(m, over || {});
  }

  const CONV = "3d1e2f40-0000-4000-8000-00000000000a";

  // The add event: p "" and o "add", message with an empty first part.
  function realAdd() {
    return sse("delta", {
      p: "",
      o: "add",
      v: {
        message: assistantMessage([""], { metadata: { is_visually_hidden_from_conversation: false, turn_id: "b1c2d3e4-0000-4000-8000-000000000001", resolved_model_slug: "gpt-5", cot_version: "v1", request_id: "9f8e7d6c-0000-4000-8000-000000000002", message_type: "next", turn_exchange_id: "11223344-0000-4000-8000-000000000003", working_turn_id: "55667788-0000-4000-8000-000000000004", model_slug: "gpt-5", default_model_slug: "auto", parent_id: "99aabbcc-0000-4000-8000-000000000005", model_switcher_deny: [] } }),
        conversation_id: CONV,
        error: null,
        error_code: null
      },
      c: 1
    });
  }

  // A message delta with no p and no o: the message object, still empty.
  function realMessageEmpty() {
    return sse("delta", {
      v: {
        message: assistantMessage([""], {
          create_time: null,
          end_turn: true,
          metadata: { exclusive_key: "0f1e2d3c-0000-4000-8000-000000000006", is_visually_hidden_from_conversation: false, rebase_developer_message: false, turn_id: "b1c2d3e4-0000-4000-8000-000000000001", resolved_model_slug: "gpt-5", cot_version: "v1", request_id: "9f8e7d6c-0000-4000-8000-000000000002", message_type: "next", turn_exchange_id: "11223344-0000-4000-8000-000000000003", working_turn_id: "55667788-0000-4000-8000-000000000004", model_slug: "gpt-5", default_model_slug: "auto", parent_id: "99aabbcc-0000-4000-8000-000000000005", model_switcher_deny: [] }
        }),
        conversation_id: CONV,
        error: null,
        error_code: null
      },
      c: 2
    });
  }

  // The message delta that carries the first two characters of the reply.
  function realMessageText(parts, extraMeta) {
    const meta = {
      citations: [],
      content_references: [],
      resolved_model_slug: "gpt-5",
      cot_version: "v1",
      conversation_followup_suggestions_eligible: true,
      request_id: "9f8e7d6c-0000-4000-8000-000000000002",
      message_type: "next",
      turn_exchange_id: "11223344-0000-4000-8000-000000000003",
      working_turn_id: "55667788-0000-4000-8000-000000000004",
      model_slug: "gpt-5",
      default_model_slug: "auto",
      parent_id: "99aabbcc-0000-4000-8000-000000000005",
      turn_id: "b1c2d3e4-0000-4000-8000-000000000001",
      streaming_parent_id: "99aabbcc-0000-4000-8000-000000000005",
      streaming_parent_revision: 3,
      model_switcher_deny: []
    };
    return sse("delta", {
      v: {
        message: assistantMessage(parts, {
          status: "in_progress",
          channel: "final",
          metadata: Object.assign(meta, extraMeta || {})
        }),
        conversation_id: CONV,
        error: null,
        error_code: null
      },
      c: 3
    });
  }

  // The patch list that appends the rest of the reply. Outer object has o:"patch".
  function realPatchList(appendText) {
    return sse("delta", {
      o: "patch",
      v: [
        { p: PATH, o: "append", v: appendText },
        { p: "/message/metadata/search_result_groups/0", o: "append", v: { 0: "group-entry-abc" } },
        { p: "/message/metadata/search_result_groups/0/entries", o: "append", v: "sixteen-chars-ab" }
      ]
    });
  }

  // The finishing patches. Outer object has a v array and no o at all.
  function realFinish() {
    return sse("delta", {
      v: [
        { p: "/message/status", o: "replace", v: "finished_successfully" },
        { p: "/message/end_turn", o: "replace", v: true },
        {
          p: "/message/metadata",
          o: "append",
          v: {
            is_complete: true,
            finish_details: { type: "stop", stop_tokens: [200002] },
            can_save: true,
            search_result_groups: []
          }
        }
      ]
    });
  }

  function realHead(echoText) {
    const echo = echoText === undefined ? "my name is " + TOKEN : echoText;
    return sse("delta_encoding", "v1") +
      sse(null, { type: "conversation_token_bundle", kind: "token", token: "x".repeat(418), conversation_id: CONV }) +
      sse(null, {
        type: "ste_input_msg",
        input_message: {
          id: "aabbccdd-0000-4000-8000-000000000007",
          author: { role: "user", name: null, metadata: {} },
          create_time: 1765207010.1,
          update_time: null,
          content: { content_type: "text", parts: [echo] },
          status: "finished_successfully",
          end_turn: null,
          weight: 1,
          metadata: { turn_id: "b1c2d3e4-0000-4000-8000-000000000001", request_id: "9f8e7d6c-0000-4000-8000-000000000002", message_source: null, turn_exchange_id: "11223344-0000-4000-8000-000000000003", working_turn_id: "55667788-0000-4000-8000-000000000004", parent_id: "99aabbcc-0000-4000-8000-000000000005" },
          recipient: "all",
          channel: null
        },
        conversation_id: CONV
      }) +
      sse(null, {
        type: "mod",
        visibility: { status: "visible", reason: null, late_ads_discard_timeout_ms: 1000 },
        content: null,
        ads_response_id: null,
        ads_response_type: "no_ads_response",
        ads_response_index: null,
        chatgpt_codex_web_routing_free_v2_group: null,
        lightweight_visibility_is_cached: null,
        late_ads_discard_timeout_ms: 1000,
        debug_info: null
      }) +
      sse(null, { type: "message_marker", conversation_id: CONV, message_id: "68f0c1e2-4a6b-4f0e-9a1b-2c3d4e5f6a7b", marker: "first_token_received", event: "start", server_request_to_marker_emitted_ms: 812 }) +
      sse(null, { type: "message_marker", conversation_id: CONV, message_id: "68f0c1e2-4a6b-4f0e-9a1b-2c3d4e5f6a7b", marker: "first_content_received", event: "start" });
  }

  function realTail() {
    return sse(null, { type: "message_marker", conversation_id: CONV, message_id: "68f0c1e2-4a6b-4f0e-9a1b-2c3d4e5f6a7b", marker: "stream_done", event: "done" }) +
      "data: [DONE]\n\n";
  }

  // The captured sequence, as it arrived: the reply text is "[[PERSON_TEST]]",
  // split as "[[" in a message-object delta and "PERSON_TEST]]" in a patch.
  function realStreamEvents() {
    return [
      realHead(),
      realAdd(),
      realMessageEmpty(),
      realMessageText(["[["]),
      realPatchList("PERSON_TEST]]"),
      realFinish(),
      realTail()
    ];
  }

  // ---- happy paths -----------------------------------------------------------

  test("token inside one event, one chunk", () =>
    expectText("token inside one event, one chunk", [ev("Hello " + TOKEN + " there") + ev("!")], "Hello PINEAPPLE there!"));

  test("token split across two byte chunks inside one event", () => {
    const full = ev("Hi " + TOKEN + "!");
    const at = bytes(full.slice(0, full.indexOf(TOKEN) + 4)).length; // lands mid-token
    return expectText("token split across two byte chunks inside one event", cut(bytes(full), at), "Hi PINEAPPLE!");
  });

  test("every possible byte split of one event gives the same result", async () => {
    const full = bytes(ev("A " + TOKEN + " B"));
    const expected = "A PINEAPPLE B";
    for (let i = 1; i < full.length; i++) {
      const out = await runStream(ns.createSseRestorer(MAP), cut(full, i));
      const got = visible(out).get(PATH);
      if (got !== expected) {
        return { name: "every possible byte split of one event gives the same result", pass: false, detail: "split at byte " + i + ": expected " + show(expected) + " got " + show(got) };
      }
    }
    return { name: "every possible byte split of one event gives the same result", pass: true, detail: (full.length - 1) + " split points checked" };
  });

  test("two tokens in one event", () =>
    expectText("two tokens in one event", [ev("A " + TOKEN + " B " + TOKEN + " C")], "A PINEAPPLE B PINEAPPLE C"));

  test("token in more than one patch (two paths)", async () => {
    const out = await runStream(ns.createSseRestorer(MAP), [ev("one " + TOKEN, PATH), ev("two " + TOKEN, PATH2)]);
    const v = visible(out);
    const ok = v.get(PATH) === "one PINEAPPLE" && v.get(PATH2) === "two PINEAPPLE";
    return { name: "token in more than one patch (two paths)", pass: ok, detail: "p0 " + show(v.get(PATH)) + ", p1 " + show(v.get(PATH2)) };
  });

  test("token in two patches on the same path", () =>
    expectText("token in two patches on the same path", [ev("a " + TOKEN), ev(" b " + TOKEN)], "a PINEAPPLE b PINEAPPLE"));

  test("token split across two events (delta boundary)", () =>
    expectText("token split across two events (delta boundary)", [ev("Hi [[PERSON_T"), ev("EST]]!")], "Hi PINEAPPLE!"));

  test("token split across three events", () =>
    expectText("token split across three events", [ev("Hi [[PER"), ev("SON_TE"), ev("ST]]!")], "Hi PINEAPPLE!"));

  test("token alone at the end of an event, text in the next", () =>
    expectText("token alone at the end of an event, text in the next", [ev(TOKEN), ev(" tail")], "PINEAPPLE tail"));

  test("several tokens spread over several events", () =>
    expectText("several tokens spread over several events",
      [ev("x " + TOKEN), ev(" y " + TOKEN + " z " + TOKEN), ev(" end")],
      "x PINEAPPLE y PINEAPPLE z PINEAPPLE end"));

  test("nested patch list (o: patch) is rewritten", async () => {
    const body = "data: " + JSON.stringify({
      p: PATH, o: "patch", v: [{ p: PATH, o: "append", v: "nested " + TOKEN }]
    }) + "\n\n";
    const out = await runStream(ns.createSseRestorer(MAP), [body]);
    const got = visible(out).get(PATH);
    const ok = got === "nested PINEAPPLE";
    return { name: "nested patch list (o: patch) is rewritten", pass: ok, detail: "visible text " + show(got) };
  });

  test("full-value replace patch is rewritten", async () => {
    const out = await runStream(ns.createSseRestorer(MAP), [ev("whole " + TOKEN, PATH, "replace")]);
    const got = visible(out).get(PATH);
    return { name: "full-value replace patch is rewritten", pass: got === "whole PINEAPPLE", detail: "visible text " + show(got) };
  });

  // ---- the real stream shapes -----------------------------------------------

  test("real stream: message-object delta then append patch restores the reply", async () => {
    const out = await runStream(ns.createSseRestorer(MAP), [realMessageText(["[["]), realPatchList("PERSON_TEST]]")]);
    const got = visible(out).get(PATH);
    const ok = got === "PINEAPPLE";
    return { name: "real stream: message-object delta then append patch restores the reply", pass: ok, detail: "visible text " + show(got) };
  });

  test("real stream: full captured sequence ends as PINEAPPLE", async () => {
    const out = await runStream(ns.createSseRestorer(MAP), realStreamEvents());
    const got = visible(out).get(PATH);
    const ok = got === "PINEAPPLE";
    return { name: "real stream: full captured sequence ends as PINEAPPLE", pass: ok, detail: "visible text " + show(got) };
  });

  test("real stream: same sequence fed in 3-byte chunks", async () => {
    const all = bytes(realStreamEvents().join(""));
    const chunks = [];
    for (let i = 0; i < all.length; i += 3) chunks.push(all.slice(i, i + 3));
    const out = await runStream(ns.createSseRestorer(MAP), chunks);
    const got = visible(out).get(PATH);
    const ok = got === "PINEAPPLE";
    return { name: "real stream: same sequence fed in 3-byte chunks", pass: ok, detail: "visible text " + show(got) + ", " + chunks.length + " chunks" };
  });

  test("real stream: non-text events come through untouched", async () => {
    const input = realStreamEvents();
    const out = await runStream(ns.createSseRestorer(MAP), input);
    const inEvents = parseSse(input.join(""));
    const outEvents = parseSse(out);
    const sameCount = inEvents.length === outEvents.length;
    const encodingKept = out.indexOf('event: delta_encoding\ndata: "v1"') !== -1;
    const finishKept = out.indexOf('"is_complete":true') !== -1 && out.indexOf('"p":"/message/end_turn","o":"replace","v":true') !== -1;
    const markersKept = out.indexOf("first_token_received") !== -1 && out.indexOf("stream_done") !== -1;
    const ok = sameCount && encodingKept && finishKept && markersKept;
    return {
      name: "real stream: non-text events come through untouched",
      pass: ok,
      detail: "events in " + inEvents.length + " out " + outEvents.length + ", delta_encoding " + (encodingKept ? "kept" : "CHANGED") + ", finishing patches " + (finishKept ? "kept" : "CHANGED") + ", markers " + (markersKept ? "kept" : "CHANGED")
    };
  });

  test("real stream: the input-message echo is restored and no token survives", async () => {
    const out = await runStream(ns.createSseRestorer(MAP), realStreamEvents());
    const noToken = out.indexOf(TOKEN) === -1;
    const echoRestored = out.indexOf("my name is PINEAPPLE") !== -1;
    const replyRestored = visible(out).get(PATH) === "PINEAPPLE";
    const ok = noToken && echoRestored && replyRestored;
    return {
      name: "real stream: the input-message echo is restored and no token survives",
      pass: ok,
      detail: "token gone " + noToken + ", echo " + (echoRestored ? "restored" : "NOT restored") + ", reply " + show(visible(out).get(PATH))
    };
  });

  test("message-object delta carrying the whole token", async () => {
    const out = await runStream(ns.createSseRestorer(MAP), [realMessageText([TOKEN])]);
    const got = visible(out).get(PATH);
    const ok = got === "PINEAPPLE";
    return { name: "message-object delta carrying the whole token", pass: ok, detail: "visible text " + show(got) };
  });

  test("message-object delta with text around the token", async () => {
    const out = await runStream(ns.createSseRestorer(MAP), [realMessageText(["sure, " + TOKEN + " it is"])]);
    const got = visible(out).get(PATH);
    const ok = got === "sure, PINEAPPLE it is";
    return { name: "message-object delta with text around the token", pass: ok, detail: "visible text " + show(got) };
  });

  test("token split across two message-object deltas (second carries the full text)", async () => {
    const out = await runStream(ns.createSseRestorer(MAP), [realMessageText(["Hi [[PERS"]), realMessageText(["Hi " + TOKEN])]);
    const got = visible(out).get(PATH);
    const ok = got === "Hi PINEAPPLE";
    return { name: "token split across two message-object deltas (second carries the full text)", pass: ok, detail: "visible text " + show(got) };
  });

  // The second delta carries only the rest of the token. The engine joins it with
  // the held tail and emits the restored word. Whether the page then reads
  // "Hi PINEAPPLE" or "PINEAPPLE" depends on whether the client merges a message
  // part or appends it, which the captured log does not settle, so this case
  // asserts what the engine emitted rather than what the client would render.
  test("token split across two message-object deltas (second carries only the rest)", async () => {
    const out = await runStream(ns.createSseRestorer(MAP), [realMessageText(["Hi [[PERS"]), realMessageText(["ON_TEST]]"])]);
    const parts = emittedParts(out);
    const got = parts ? parts[0] : undefined;
    const ok = got === "PINEAPPLE";
    return { name: "token split across two message-object deltas (second carries only the rest)", pass: ok, detail: "second delta part is " + show(got) + " (held tail joined; a client that appends would show \"Hi PINEAPPLE\")" };
  });

  test("message-object delta with a non-string part is left alone", async () => {
    const out = await runStream(ns.createSseRestorer(MAP), [realMessageText([42]), realPatchList("[[PERSON_TEST]]")]);
    const got = visible(out).get(PATH);
    const keptNumber = out.indexOf('"parts":[42]') !== -1;
    const ok = keptNumber && got === "PINEAPPLE";
    return { name: "message-object delta with a non-string part is left alone", pass: ok, detail: "number part " + (keptNumber ? "kept" : "CHANGED") + ", later text " + show(got) };
  });

  test("patch list whose outer object has no o at all", () =>
    expectText("patch list whose outer object has no o at all",
      ["data: " + JSON.stringify({ v: [{ p: PATH, o: "append", v: "no-o " + TOKEN }] }) + "\n\n"],
      "no-o PINEAPPLE"));

  test("message-object delta and append patch on a second part", async () => {
    const out = await runStream(ns.createSseRestorer(MAP), [
      realMessageText(["first part", "tail [[PER"]),
      "data: " + JSON.stringify({ o: "patch", v: [{ p: PATH2, o: "append", v: "SON_TEST]]" }] }) + "\n\n"
    ]);
    const v = visible(out);
    const ok = v.get(PATH) === "first part" && v.get(PATH2) === "tail PINEAPPLE";
    return { name: "message-object delta and append patch on a second part", pass: ok, detail: "p0 " + show(v.get(PATH)) + ", p1 " + show(v.get(PATH2)) };
  });

  // ---- things that must not be touched --------------------------------------

  test("non-string patch value is left alone and the stream keeps working", async () => {
    const num = "data: " + JSON.stringify({ p: PATH2, o: "replace", v: 42 }) + "\n\n";
    const obj = "data: " + JSON.stringify({ p: "/metadata", o: "replace", v: { a: 1 } }) + "\n\n";
    const out = await runStream(ns.createSseRestorer(MAP), [num, obj, ev("still " + TOKEN)]);
    const parsed = parseSse(out);
    const okNum = parsed[0] === JSON.stringify({ p: PATH2, o: "replace", v: 42 });
    const okObj = parsed[1] === JSON.stringify({ p: "/metadata", o: "replace", v: { a: 1 } });
    const got = visible(out).get(PATH);
    const ok = okNum && okObj && got === "still PINEAPPLE";
    return {
      name: "non-string patch value is left alone and the stream keeps working",
      pass: ok,
      detail: "number patch " + (okNum ? "unchanged" : "CHANGED") + ", object patch " + (okObj ? "unchanged" : "CHANGED") + ", later text " + show(got)
    };
  });

  test("malformed JSON event passes through untouched, stream continues", async () => {
    const broken = 'data: {"p":"' + PATH + '","o":"append","v":"oops\n\n';
    const out = await runStream(ns.createSseRestorer(MAP), [broken, ev("after " + TOKEN)]);
    const okBroken = out.indexOf('"v":"oops') !== -1;
    const got = visible(out).get(PATH);
    const ok = okBroken && got === "after PINEAPPLE";
    return { name: "malformed JSON event passes through untouched, stream continues", pass: ok, detail: "broken event kept " + (okBroken ? "verbatim" : "NOT kept") + ", later text " + show(got) };
  });

  test("data: [DONE] passes through", async () => {
    const out = await runStream(ns.createSseRestorer(MAP), ["data: [DONE]\n\n"]);
    return { name: "data: [DONE] passes through", pass: out === "data: [DONE]\n\n", detail: show(out) };
  });

  test("no token: output bytes are identical to input bytes", async () => {
    const input = ev("nothing to see here") + 'event: delta\ndata: {"p":"/x","o":"append","v":"plain"}\n\n' + "data: [DONE]\n\n";
    const out = await runStream(ns.createSseRestorer(MAP), [input]);
    const same = out === input;
    return { name: "no token: output bytes are identical to input bytes", pass: same, detail: same ? "identical, " + out.length + " chars" : "changed" };
  });

  test("a stream with no token is byte-identical even with message deltas", async () => {
    const input = realHead("my name is PINEAPPLE") + realAdd() + realMessageEmpty() + realMessageText(["just text, no token"]) + realFinish() + realTail();
    const out = await runStream(ns.createSseRestorer(MAP), [input]);
    const same = out === input;
    return { name: "a stream with no token is byte-identical even with message deltas", pass: same, detail: same ? "identical, " + out.length + " chars" : "changed" };
  });

  test("CRLF framing is preserved", async () => {
    const input = 'data: {"p":"' + PATH + '","o":"append","v":"crlf ' + TOKEN + '"}\r\n\r\n';
    const out = await runStream(ns.createSseRestorer(MAP), [input]);
    const keepsCrlf = out.indexOf("\r\n\r\n") !== -1;
    const got = visible(out).get(PATH);
    const ok = keepsCrlf && got === "crlf PINEAPPLE";
    return { name: "CRLF framing is preserved", pass: ok, detail: "CRLF kept " + keepsCrlf + ", visible text " + show(got) };
  });

  test("multi-byte UTF-8 split at awkward byte boundaries", async () => {
    const text = "مرحبا 😀 " + TOKEN + " نهاية";
    const full = bytes(ev(text));
    const expected = "مرحبا 😀 PINEAPPLE نهاية";
    for (let i = 1; i < full.length; i += 3) {
      const out = await runStream(ns.createSseRestorer(MAP), cut(full, i));
      const got = visible(out).get(PATH);
      if (got !== expected) {
        return { name: "multi-byte UTF-8 split at awkward byte boundaries", pass: false, detail: "split at byte " + i + ": got " + show(got) };
      }
    }
    return { name: "multi-byte UTF-8 split at awkward byte boundaries", pass: true, detail: "Arabic + emoji intact at every 3rd byte boundary" };
  });

  test("replacement text containing $ and backslashes is literal", async () => {
    const tricky = "R&D $5.00 \\1 ${x} $&";
    const map = new Map([[TOKEN, tricky]]);
    return expectText("replacement text containing $ and backslashes is literal", [ev("cost: " + TOKEN + ".")], "cost: " + tricky + ".", map);
  });

  test("two tokens with different originals in one event", async () => {
    const map = new Map([[TOKEN, "PINEAPPLE"], ["[[EMAIL_TEST]]", "ganna@example.com"]]);
    return expectText("two tokens with different originals in one event",
      [ev("who " + TOKEN + " mail [[EMAIL_TEST]] ok")], "who PINEAPPLE mail ganna@example.com ok", map);
  });

  test("held tail is flushed at end of stream, nothing lost", async () => {
    const out = await runStream(ns.createSseRestorer(MAP), [ev("end [[PERSON")]);
    const got = visible(out).get(PATH);
    const ok = got === "end [[PERSON";
    return { name: "held tail is flushed at end of stream, nothing lost", pass: ok, detail: "visible text " + show(got) };
  });

  test("a partial token that is not a token is shown as typed", () =>
    expectText("a partial token that is not a token is shown as typed",
      [ev("look [[PERSON"), ev("X]] ok")], "look [[PERSONX]] ok"));

  // ---- per-request isolation ------------------------------------------------

  test("two concurrent requests keep their own maps", async () => {
    const a = ns.createSseRestorer(new Map([[TOKEN, "PINEAPPLE"]]));
    const b = ns.createSseRestorer(new Map([[TOKEN, "BANANA"]]));
    const input = [ev("first " + TOKEN), ev(" then [[PER"), ev("SON_TEST]] end")];
    const [outA, outB] = await Promise.all([runStream(a, input), runStream(b, input)]);
    const gotA = visible(outA).get(PATH);
    const gotB = visible(outB).get(PATH);
    const ok = gotA === "first PINEAPPLE then PINEAPPLE end" && gotB === "first BANANA then BANANA end";
    return { name: "two concurrent requests keep their own maps", pass: ok, detail: "A " + show(gotA) + ", B " + show(gotB) };
  });

  test("a held tail in one request does not leak into another", async () => {
    const a = ns.createSseRestorer(new Map([[TOKEN, "PINEAPPLE"]]));
    const b = ns.createSseRestorer(new Map([[TOKEN, "PINEAPPLE"]]));
    const outA = await runStream(a, [ev("hold [[PER")]); // A ends mid-token
    const outB = await runStream(b, [ev("clean " + TOKEN)]);
    const gotA = visible(outA).get(PATH);
    const gotB = visible(outB).get(PATH);
    const ok = gotA === "hold [[PER" && gotB === "clean PINEAPPLE";
    return { name: "a held tail in one request does not leak into another", pass: ok, detail: "A " + show(gotA) + ", B " + show(gotB) };
  });

  test("a token from another request's map is left alone", async () => {
    const a = ns.createSseRestorer(new Map([[TOKEN, "PINEAPPLE"]]));
    const out = await runStream(a, [ev("other [[EMAIL_TEST]] here")]);
    const got = visible(out).get(PATH);
    const ok = got === "other [[EMAIL_TEST]] here";
    return { name: "a token from another request's map is left alone", pass: ok, detail: "visible text " + show(got) };
  });

  // ---- request side (masking) -----------------------------------------------

  test("maskConversation masks the typed text and builds this request's map", () => {
    const body = JSON.stringify({ messages: [{ content: { parts: ["my name is PINEAPPLE"] } }] });
    const t = ns.maskConversation(body, new Map());
    const sent = JSON.parse(t.body).messages[0].content.parts[0];
    const ok = t.replaced === 1 && sent === "my name is " + TOKEN && t.map.get(TOKEN) === "PINEAPPLE" && !t.blocked;
    return { name: "maskConversation masks the typed text and builds this request's map", pass: ok, detail: "sent " + show(sent) + ", map size " + t.map.size };
  });

  test("maskConversation still blocks BLOCKME", () => {
    const body = JSON.stringify({ messages: [{ content: { parts: ["please BLOCKME now"] } }] });
    const t = ns.maskConversation(body, new Map());
    return { name: "maskConversation still blocks BLOCKME", pass: t.blocked === true, detail: "blocked " + t.blocked };
  });

  test("maskConversation leaves a body without triggers alone", () => {
    const body = JSON.stringify({ messages: [{ content: { parts: ["hello"] } }] });
    const t = ns.maskConversation(body, new Map());
    const ok = t.body === body && t.replaced === 0 && t.map.size === 0;
    return { name: "maskConversation leaves a body without triggers alone", pass: ok, detail: "body unchanged " + (t.body === body) + ", map size " + t.map.size };
  });

  // ---- uploads --------------------------------------------------------------

  function b64ToText(b64) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new TextDecoder().decode(bytes);
  }

  test("upload: the bytes that reach the service are the file, unchanged", async () => {
    const original = "سطر عربي\r\nphone 01012345678\r\n";
    let seen = null;
    ns.setFileTransport(async (payload) => {
      seen = payload.bytes;
      return { status: "protected", bytes: new TextEncoder().encode("masked").buffer, mapping: {}, kind: "text" };
    });
    await ns.maskUploadBlob(new Blob([original], { type: "text/plain" }));
    ns.setFileTransport(null);
    const back = seen === null ? "" : b64ToText(seen);
    return {
      name: "upload: the bytes that reach the service are the file, unchanged",
      pass: back === original,
      detail: "round trip " + (back === original ? "identical" : JSON.stringify(back.slice(0, 40)))
    };
  });

  test("upload: masked bytes and the new size come back", async () => {
    const masked = new TextEncoder().encode("phone [[PHONE_A1B2]]");
    ns.setFileTransport(async () => ({
      status: "protected", bytes: masked.buffer.slice(0),
      mapping: { "[[PHONE_A1B2]]": "01012345678" }, kind: "text", mime_type: "text/plain"
    }));
    const blob = new Blob(["phone 01012345678"], { type: "text/plain" });
    const r = await ns.maskUploadBlob(blob);
    ns.setFileTransport(null);
    const text = await r.blob.text();
    const ok = text === "phone [[PHONE_A1B2]]" && r.size_in === blob.size
      && r.blob.size === masked.length && r.blob.type === "text/plain"
      && Object.keys(r.mapping).length === 1 && r.kind === "text";
    return { name: "upload: masked bytes and the new size come back", pass: ok,
      detail: "text " + JSON.stringify(text) + ", sizes " + blob.size + " -> " + r.blob.size };
  });

  test("upload: a picture of the same length goes through", async () => {
    const blob = new Blob([new Uint8Array(40)], { type: "image/webp" });
    ns.setFileTransport(async () => ({
      status: "protected", bytes: new Uint8Array(40).buffer, mapping: {}, kind: "image",
      mime_type: "image/webp"
    }));
    const r = await ns.maskUploadBlob(blob);
    ns.setFileTransport(null);
    const ok = r.blob.size === blob.size && r.blob.type === "image/webp";
    return { name: "upload: a picture of the same length goes through", pass: ok,
      detail: "sizes " + blob.size + " -> " + r.blob.size + ", type " + r.blob.type };
  });

  test("upload: a picture whose masked length changed is stopped here", async () => {
    const blob = new Blob([new Uint8Array(40)], { type: "image/webp" });
    ns.setFileTransport(async () => ({
      status: "protected", bytes: new Uint8Array(55).buffer, mapping: {}, kind: "image",
      mime_type: "image/webp"
    }));
    let why = "";
    try {
      await ns.maskUploadBlob(blob);
    } catch (e) {
      why = String(e && e.message);
    }
    ns.setFileTransport(null);
    const ok = why.indexOf("declares the size") >= 0 && why.indexOf("55") >= 0;
    return { name: "upload: a picture whose masked length changed is stopped here", pass: ok, detail: why };
  });

  test("upload: a refusal rejects with the service reason", async () => {
    ns.setFileTransport(async () => ({ status: "blocked", outbound_allowed: false, reason: "the file contains a password or a key, so it was stopped" }));
    let why = "";
    try {
      await ns.maskUploadBlob(new Blob(["password: Hunter2xyz"], { type: "text/plain" }));
    } catch (e) {
      why = String(e && e.message);
    }
    ns.setFileTransport(null);
    return { name: "upload: a refusal rejects with the service reason", pass: why.indexOf("password") >= 0, detail: why };
  });

  test("upload: an empty file is refused before any request", async () => {
    let called = false;
    ns.setFileTransport(async () => { called = true; return { status: "protected", bytes: new ArrayBuffer(4), mapping: {} }; });
    let why = "";
    try {
      await ns.maskUploadBlob(new Blob([], { type: "text/plain" }));
    } catch (e) {
      why = String(e && e.message);
    }
    ns.setFileTransport(null);
    return { name: "upload: an empty file is refused before any request",
      pass: !called && why.indexOf("empty") >= 0, detail: "called " + called + ", " + why };
  });

  test("upload: an oversized file is refused before any request", async () => {
    let called = false;
    ns.setFileTransport(async () => { called = true; return { status: "protected", bytes: new ArrayBuffer(4), mapping: {} }; });
    let why = "";
    try {
      await ns.maskUploadBlob(new Blob([new Uint8Array(5 * 1024 * 1024 + 1)], { type: "text/plain" }));
    } catch (e) {
      why = String(e && e.message);
    }
    ns.setFileTransport(null);
    return { name: "upload: an oversized file is refused before any request",
      pass: !called && why.indexOf("masks up to") >= 0, detail: "called " + called + ", " + why };
  });

  test("upload: the attachment size is fixed by the upload id", () => {
    const hex = "0000000073108246a25019decf5c737a";
    ns.recordUploadFix(hex, 50, 56, "");
    const body = { messages: [{ metadata: { attachments: [{ id: "file_" + hex, size: 50 }] } }] };
    const n = ns.fixAttachmentSizes(body);
    const size = body.messages[0].metadata.attachments[0].size;
    return { name: "upload: the attachment size is fixed by the upload id",
      pass: n === 1 && size === 56, detail: "adjusted " + n + ", size " + size };
  });

  test("upload: an attachment from another upload is left alone", () => {
    const mine = "11111111111111111111111111111111";
    const other = "22222222222222222222222222222222";
    ns.recordUploadFix(mine, 10, 12, "");
    const body = { messages: [{ metadata: { attachments: [{ id: "file_" + other, size: 10 }] } }] };
    const n = ns.fixAttachmentSizes(body);
    const size = body.messages[0].metadata.attachments[0].size;
    return { name: "upload: an attachment from another upload is left alone",
      pass: n === 0 && size === 10, detail: "adjusted " + n + ", size " + size };
  });

  // ---- runner ---------------------------------------------------------------

  async function run() {
    if (!ns || typeof ns.createSseRestorer !== "function") {
      return [{
        name: "load probe-main.js",
        pass: false,
        detail: "window.GovShieldSpike is missing. Keep probe-main.js in the same folder as selftest.html and reload the page."
      }];
    }
    const results = [];
    for (const c of cases) {
      try {
        results.push(await c.fn());
      } catch (e) {
        results.push({ name: c.name, pass: false, detail: "threw: " + (e && e.message ? e.message : String(e)) });
      }
    }
    return results;
  }

  // The captured reply, replayed through the real engine, for the page to show.
  async function replay() {
    const out = await runStream(ns.createSseRestorer(MAP), realStreamEvents());
    return { text: visible(out).get(PATH) || "", raw: out };
  }

  window.GovShieldSelfTest = { run, replay, cases, engineVersion: ns ? ns.version : "none" };
})();
