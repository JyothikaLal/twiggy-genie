import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";
// Transpile the actual client module with the existing TypeScript dependency;
// no extra test runner or network access required.
const source = readFileSync(new URL("../src/api.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { SSEParser, streamChat, ApiError } = await import("data:text/javascript;base64," + Buffer.from(js).toString("base64"));
const encode = s => new TextEncoder().encode(s);
const frame = e => `event: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`;
test("SSE supports single-byte UTF-8 chunks and CRLF", () => {
  const parser = new SSEParser(), decoder = new TextDecoder();
  const expected = [{ type: "delta", text: "₹272 • मसाला" }, { type: "notice", message: "ready" }];
  const bytes = encode(expected.map(frame).join("").replaceAll("\n", "\r\n"));
  const events = [];
  for (const byte of bytes) events.push(...parser.push(decoder.decode(Uint8Array.of(byte), {stream:true})));
  events.push(...parser.push(decoder.decode())); parser.finish();
  assert.deepEqual(events, expected);
});
test("SSE comments and multiple data lines", () => {
  const parser = new SSEParser();
  assert.deepEqual(parser.push(': heartbeat\n\nevent: delta\ndata: {"type":"delta",\ndata: "text":"hello"}\n\n'), [{type:"delta",text:"hello"}]);
  parser.finish();
});
test("incomplete event is rejected", () => {
  const parser = new SSEParser();
  parser.push('data: {"type":"delta"');
  assert.throws(() => parser.finish(), /incomplete/);
});
test("streamChat sends a bearer-authenticated POST and returns done", async () => {
  const original = globalThis.fetch, seen = [];
  const result = { text: "Confirmed", status: "CONFIRMATION_REQUIRED" };
  globalThis.fetch = async (url, request) => {
    assert.equal(url, "/api/chat/sessions/chat-id/stream");
    assert.equal(request.headers.Authorization, "Bearer test-token");
    assert.deepEqual(JSON.parse(request.body), { message: "preview cart" });
    const bytes = encode(frame({type:"delta",text:"Confirmed"}) + frame({type:"done",result}));
    return new Response(new ReadableStream({start(c){c.enqueue(bytes.subarray(0,10));c.enqueue(bytes.subarray(10));c.close();}}), {headers:{"content-type":"text/event-stream"}});
  };
  try { assert.deepEqual(await streamChat("test-token", "chat-id", "preview cart", e => seen.push(e)), result); assert.deepEqual(seen.map(e=>e.type), ["delta","done"]); }
  finally {globalThis.fetch = original;}
});
test("streamChat rejects a missing done and does not retry", async () => {
  const original = globalThis.fetch; let calls = 0;
  globalThis.fetch = async () => { calls++; return new Response(frame({type:"delta",text:"partial"}), {headers:{"content-type":"text/event-stream"}}); };
  try { await assert.rejects(streamChat("x","y","yes",()=>{}), /interrupted/); assert.equal(calls,1); }
  finally {globalThis.fetch = original;}
});
test("authentication error is surfaced before stream parsing", async () => {
  const original=globalThis.fetch;
  globalThis.fetch=async()=>new Response(JSON.stringify({detail:"Bearer token required"}),{status:401,headers:{"content-type":"application/json"}});
  try { await assert.rejects(streamChat("x","y","yes",()=>{}), e=>e instanceof ApiError && e.status===401); }
  finally {globalThis.fetch=original;}
});
