// Runtime harness for MobileGoogleOAuthLinkHandler. It runs the actual module with native mocks.
const path = require("path");
const fs = require("fs");
const Module = require("module");
const babel = require("@babel/core");

const SRC = path.join(__dirname, "../src/components/MobileGoogleOAuthLinkHandler.js");
const code = babel.transformSync(fs.readFileSync(SRC, "utf8"), {
  filename: SRC,
  babelrc: false,
  configFile: false,
  plugins: [require.resolve("@babel/plugin-transform-modules-commonjs")],
}).code;

function run({ initialUrl, events = [], exchangeImpl }) {
  const log = { exchange: [], alerts: [], dismiss: 0, errors: [], logs: [] };
  let urlListener = null;
  // React Native's Linking intentionally has no parse method.
  const Linking = {
    openURL() {},
    canOpenURL() {},
    openSettings() {},
    sendIntent() {},
    getInitialURL: async () => initialUrl || null,
    addEventListener: (type, callback) => {
      urlListener = callback;
      return { remove() {} };
    },
  };
  const ExpoLinking = {
    ...Linking,
    parse: (u) => {
      const x = new URL(u);
      return {
        scheme: x.protocol.replace(":", ""),
        hostname: x.hostname || null,
        queryParams: Object.fromEntries(x.searchParams),
      };
    },
  };
  const mocks = {
    react: {
      useRef: (value) => ({ current: value }),
      useCallback: (callback) => callback,
      useEffect: (effect) => {
        effect();
      },
    },
    "react-native": { Alert: { alert: (...a) => log.alerts.push(a) } },
    "expo-linking": ExpoLinking,
    "expo-web-browser": {
      dismissBrowser: async () => {
        log.dismiss++;
      },
    },
    "../context/AuthContext": {
      useAuth: () => ({
        googleMobileExchange: async (code) => {
          log.exchange.push(code);
          return exchangeImpl ? exchangeImpl(code) : { role: "organizer" };
        },
        loading: false,
      }),
    },
    "../api/client": { apiErr: (e) => e?.response?.data?.detail || e.message },
  };
  const m = new Module(SRC);
  m.filename = SRC;
  m.paths = Module._nodeModulePaths(path.dirname(SRC));
  const origReq = m.require.bind(m);
  m.require = (id) => (id in mocks ? mocks[id] : origReq(id));
  m._compile(code, SRC);
  const Comp = m.exports.default;
  return (async () => {
    const onUnhandled = (error) => log.errors.push(String(error?.message || error));
    process.on("unhandledRejection", onUnhandled);
    Comp();
    await new Promise((r) => setTimeout(r, 30));
    for (const url of events) {
      urlListener({ url });
    }
    await new Promise((r) => setTimeout(r, 50));
    process.off("unhandledRejection", onUnhandled);
    return log;
  })();
}

(async () => {
  const originalInfo = console.info;
  const originalDebug = console.debug;
  const originalWarn = console.warn;
  const originalError = console.error;
  console.info = () => {};
  console.debug = () => {};
  console.warn = () => {};
  console.error = () => {};
  const results = {};
  results.cold = await run({ initialUrl: "eventra://oauth?code=gex_TEST1" });
  results.resume = await run({ events: ["eventra://oauth?code=gex_TEST2"] });
  results.coldAndDuplicate = await run({
    initialUrl: "eventra://oauth?code=gex_A",
    events: ["eventra://oauth?code=gex_A", "eventra://oauth?code=gex_A"],
  });
  results.errorQuery = await run({
    events: ["eventra://oauth?error=google_sign_in_failed"],
  });
  results.otherLinks = await run({
    events: [
      "eventra://oauth",
      "eventra://redirect?foo=1",
      "com.googleusercontent.apps.x:/oauth2redirect?code=abc",
      "https://eventvexa.com/x?code=1",
    ],
  });
  results.failure = await run({
    events: ["eventra://oauth?code=bad"],
    exchangeImpl: () => {
      const error = new Error("x");
      error.response = {
        data: { detail: "Invalid or expired Google mobile exchange code." },
      };
      throw error;
    },
  });
  console.info = originalInfo;
  console.debug = originalDebug;
  console.warn = originalWarn;
  console.error = originalError;
  console.log(JSON.stringify(results, null, 1));
})();
