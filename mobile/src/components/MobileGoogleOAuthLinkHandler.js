import { useCallback, useEffect, useRef } from "react";
import { Alert, Linking } from "react-native";
import * as WebBrowser from "expo-web-browser";
import { useAuth } from "../context/AuthContext";
import { apiErr } from "../api/client";

const OAUTH_SCHEME = "eventra";
const OAUTH_HOST = "oauth";
// REMINDER: DO NOT HARDCODE THE URL, OR ADD ANY FALLBACKS OR REDIRECT URLS, THIS BREAKS THE AUTH

function parseOAuthUrl(url) {
  const parsed = Linking.parse(url);
  const query = parsed.queryParams || {};
  const code = typeof query.code === "string" ? query.code.trim() : "";
  const error = typeof query.error === "string" ? query.error.trim() : "";

  return {
    code,
    error,
    isCompatibilityOAuth:
      parsed.scheme === OAUTH_SCHEME && parsed.hostname === OAUTH_HOST,
  };
}

async function dismissOAuthBrowser() {
  try {
    await WebBrowser.dismissBrowser();
  } catch (error) {
    console.debug("[EventVexa OAuth] browser dismissal unavailable", error?.message);
  }
}

export default function MobileGoogleOAuthLinkHandler() {
  const { googleMobileExchange } = useAuth();
  const handledCodes = useRef(new Set());

  const handleOAuthUrl = useCallback(
    async (url) => {
      const { code, error, isCompatibilityOAuth } = parseOAuthUrl(url);

      if (!isCompatibilityOAuth) {
        return;
      }

      console.info("[EventVexa OAuth] OAuth deep link received", { url });

      if (error) {
        await dismissOAuthBrowser();
        console.warn("[EventVexa OAuth] OAuth callback returned an error", { error });
        Alert.alert(
          "Google sign-in failed",
          "Google sign-in was not completed. Please try again."
        );
        return;
      }

      if (!code) {
        return;
      }

      if (handledCodes.current.has(code)) {
        console.debug("[EventVexa OAuth] exchange code already handled");
        return;
      }

      handledCodes.current.add(code);
      console.info("[EventVexa OAuth] exchange code parsed");
      await dismissOAuthBrowser();
      console.info("[EventVexa OAuth] exchange request started");

      try {
        const user = await googleMobileExchange(code);
        console.info("[EventVexa OAuth] exchange request completed", { role: user.role });
        console.info("[EventVexa OAuth] navigation completed", { role: user.role });
      } catch (requestError) {
        console.error("[EventVexa OAuth] exchange request failed", requestError);
        Alert.alert("Google sign-in failed", apiErr(requestError));
      }
    },
    [googleMobileExchange]
  );

  useEffect(() => {
    let mounted = true;

    const handleInitialUrl = async () => {
      const initialUrl = await Linking.getInitialURL();

      if (mounted && initialUrl) {
        await handleOAuthUrl(initialUrl);
      }
    };

    void handleInitialUrl();

    const subscription = Linking.addEventListener("url", ({ url }) => {
      void handleOAuthUrl(url);
    });

    return () => {
      mounted = false;
      subscription.remove();
    };
  }, [handleOAuthUrl]);

  return null;
}