// Behavioral test for MobileOtpScreen stale-number path using a minimal hook shim (no network, no SMS)
const fs = require("fs");
const path = require("path");
const babel = require("@babel/core");
const Module = require("module");

const SRC = "/app/mobile/src/screens/auth/MobileOtpScreen.js";
const code = babel.transformSync(fs.readFileSync(SRC, "utf8"), {
  babelrc: false, configFile: false, filename: SRC,
  plugins: ["@babel/plugin-transform-react-jsx", "@babel/plugin-transform-modules-commonjs"],
}).code;

// --- minimal hook runtime ---
let states = [], idx = 0, effects = [], prevDeps = [];
const React = {
  createElement: (type, props, ...children) => ({ type, props: { ...(props || {}), children } }),
  Fragment: "Fragment",
  useState: (init) => {
    const i = idx++;
    if (!(i in states)) states[i] = init;
    return [states[i], (v) => { states[i] = typeof v === "function" ? v(states[i]) : v; }];
  },
  useEffect: (fn, deps) => { const i = idx++; effects.push({ i, fn, deps }); },
};
const calls = [];
let nextRequestReject = false;
let pendingNext = false, pendingResolve = null, pendingReject = null;
const maybePending = (val) => {
  if (!pendingNext) return val;
  pendingNext = false;
  return new Promise((res, rej) => { pendingResolve = res; pendingReject = () => rej(new Error("x")); });
};
const mocks = {
  react: { ...React, default: React, __esModule: true },
  "react-native": { View: "View", Text: "Text", StyleSheet: { create: (s) => s } },
  "../../context/AuthContext": { useAuth: () => ({
    mobileRequest: async (m) => { calls.push(["request", m]); if (nextRequestReject) { nextRequestReject = false; throw new Error("x"); } return maybePending({ cooldown: 30 }); },
    mobileVerify: async (m, o) => { calls.push(["verify", m, o]); return maybePending({}); },
  }) },
  "../../components/ui": { Button: "Button", Input: "Input", H1: "H1", Muted: "Muted", Overline: "Overline", Screen: "Screen" },
  "../../api/client": { apiErr: () => "API_ERR" },
  "../../theme": { colors: { danger: "#f00" }, spacing: (n) => n, font: { small: 12 } },
};
const m = new Module(SRC);
m.require = (id) => { if (id in mocks) return mocks[id]; throw new Error("unmocked " + id); };
m._compile(code, SRC);
const Screen = m.exports.default;

let tree;
function render() { idx = 0; effects = []; tree = Screen(); effects.forEach(({ i, fn, deps }) => {
  const p = prevDeps[i]; if (!p || deps.some((d, k) => d !== p[k])) { fn(); prevDeps[i] = deps; } }); }
function find(id, node = tree) {
  if (!node || typeof node !== "object") return null;
  if (Array.isArray(node)) { for (const n of node) { const r = find(id, n); if (r) return r; } return null; }
  if (node.props && node.props.testID === id) return node;
  return find(id, node.props && node.props.children);
}
function text(node = tree) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node !== "object") return String(node);
  if (Array.isArray(node)) return node.map(text).join("");
  return text(node.props && node.props.children);
}
const flush = () => new Promise((r) => setImmediate(r));
let fail = 0;
const check = (ok, msg) => { console.log(ok ? "PASS" : "FAIL", msg); if (!ok) fail++; };
// stop timers from cooldown interval
const realSI = global.setInterval; global.setInterval = () => 0; global.clearInterval = () => {};

(async () => {
  render();
  find("mobile-input").props.onChangeText("98765 43210"); render();
  find("mobile-request-otp").props.onPress(); await flush(); render();
  check(calls.at(-1)[1] === "+919876543210", "first request goes to A (+919876543210)");
  check(!!find("mobile-otp-input") && text().includes("+919876543210"), "OTP step shows A");
  check(find("mobile-resend-otp").props.disabled === true, "resend disabled during cooldown");

  find("mobile-otp-input").props.onChangeText("1234"); render();
  find("mobile-edit-number").props.onPress(); render();
  check(!!find("mobile-input") && !find("mobile-otp-input"), "edit returns to phone step");
  check(states[1] === "" && states[2] === "" && states[6] === 0 && states[5] === "", "edit clears mobile/otp/cooldown/error");

  find("mobile-input").props.onChangeText("8123456789"); render();
  find("mobile-request-otp").props.onPress(); await flush(); render();
  check(calls.at(-1)[0] === "request" && calls.at(-1)[1] === "+918123456789", "STALE PATH: second request goes to B (+918123456789), got " + calls.at(-1)[1]);
  check(text().includes("+918123456789") && !text().includes("+919876543210"), "OTP step shows B, not A");

  // resend uses stored mobile (B) even if phoneInput were different
  states[6] = 0; render();
  find("mobile-resend-otp").props.onPress(true); await flush(); render();
  check(calls.at(-1)[1] === "+918123456789", "resend uses stored mobile B");

  find("mobile-otp-input").props.onChangeText("654321"); render();
  find("mobile-verify-otp").props.onPress(); await flush(); render();
  check(calls.at(-1)[0] === "verify" && calls.at(-1)[1] === "+918123456789" && calls.at(-1)[2] === "654321", "verify sends B + OTP");

  // invalid number on phone step after edit: no request
  find("mobile-edit-number").props.onPress(); render();
  const n = calls.length;
  find("mobile-input").props.onChangeText("5123456789"); render();
  find("mobile-request-otp").props.onPress(); await flush(); render();
  check(calls.length === n && text().includes("valid 10-digit"), "invalid start digit 5 rejected without request");

  // API error path
  find("mobile-input").props.onChangeText("+91 70000 00000"); render();
  nextRequestReject = true;
  find("mobile-request-otp").props.onPress(); await flush(); render();
  check(!!find("mobile-input") && text().includes("API_ERR"), "API error stays on phone step and shows error");

  // in-flight guard: edit/resend disabled while a resend or verify request is pending
  pendingNext = true;
  find("mobile-input").props.onChangeText("9000000001"); render();
  find("mobile-request-otp").props.onPress(); await flush(); render();
  check(find("mobile-request-otp").props.loading === true, "send button loading while first request pending");
  pendingResolve({ cooldown: 30 }); await flush(); render();
  check(!!find("mobile-otp-input") && find("mobile-edit-number").props.disabled === false, "edit enabled when idle on OTP step");
  states[6] = 0; render();
  pendingNext = true;
  find("mobile-resend-otp").props.onPress(); await flush(); render();
  check(find("mobile-edit-number").props.disabled === true, "edit disabled while resend pending");
  check(find("mobile-resend-otp").props.disabled === true, "resend disabled while resend pending");
  pendingResolve({ cooldown: 30 }); await flush(); render();
  check(find("mobile-edit-number").props.disabled === false, "edit re-enabled after resend completes");
  find("mobile-otp-input").props.onChangeText("111111"); render();
  pendingNext = true;
  find("mobile-verify-otp").props.onPress(); await flush(); render();
  check(find("mobile-edit-number").props.disabled === true && find("mobile-verify-otp").props.loading === true, "edit disabled while verify pending");
  pendingReject(); await flush(); render();
  check(find("mobile-edit-number").props.disabled === false && text().includes("API_ERR"), "edit re-enabled after verify error");

  // normalizer edge cases
  const fn = eval("(" + fs.readFileSync(SRC, "utf8").match(/function normalizeIndianMobile[\s\S]*?\n}/)[0] + ")");
  const cases = { "+919876543210": "+919876543210", "91 6000000000": "+916000000000", "0 7000000000": "+917000000000",
    "5876543210": null, "+91 5876543210": null, "0123456789": null, "98765432101": null, "919876": null, "+1 9876543210": null, "00919876543210": null };
  for (const [k, v] of Object.entries(cases)) check(fn(k) === v, `normalize ${JSON.stringify(k)} -> ${fn(k)} (expected ${v})`);

  global.setInterval = realSI;
  console.log(fail ? `FAILED ${fail}` : "ALL PASS");
  process.exit(fail ? 1 : 0);
})();
