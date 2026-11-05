import { useCallback, useEffect, useRef } from "react";
import { Alert } from "react-native";
import * as Linking from "expo-linking";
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
  const { googleMobileExchange, loading } = useAuth();
  const handledCodes = useRef(new Set());
  const initialUrlRead = useRef(false);
  const pendingUrl = useRef(null);

  const handleOAuthUrl = useCallback(
    async (url) => {
      try {
        const { code, error, isCompatibilityOAuth } = parseOAuthUrl(url);

        if (!isCompatibilityOAuth) {
          return;
        }

        console.info("[EventVexa OAuth] OAuth deep link received", { url });

        if (!code && !error) {
          return;
        }

        await dismissOAuthBrowser();

        if (loading) {
          pendingUrl.current = url;
          console.debug("[EventVexa OAuth] OAuth link queued until session restore completes");
          return;
        }

        if (error) {
          console.warn("[EventVexa OAuth] OAuth callback returned an error", { error });
          Alert.alert(
            "Google sign-in failed",
            "Google sign-in was not completed. Please try again."
          );
          return;
        }

        if (handledCodes.current.has(code)) {
          console.debug("[EventVexa OAuth] exchange code already handled");
          return;
        }

        handledCodes.current.add(code);
        console.info("[EventVexa OAuth] exchange code parsed");
        console.info("[EventVexa OAuth] exchange request started");
        const user = await googleMobileExchange(code);
        console.info("[EventVexa OAuth] exchange request completed", { role: user.role });
        console.info("[EventVexa OAuth] navigation completed", { role: user.role });
      } catch (requestError) {
        console.error("[EventVexa OAuth] OAuth deep-link handling failed", requestError);
        Alert.alert("Google sign-in failed", apiErr(requestError));
      }
    },
    [googleMobileExchange, loading]
  );

  useEffect(() => {
    let mounted = true;

    const handleInitialUrl = async () => {
      try {
        const initialUrl = await Linking.getInitialURL();

        if (mounted && initialUrl) {
          await handleOAuthUrl(initialUrl);
        }
      } catch (error) {
        console.error("[EventVexa OAuth] initial deep link could not be read", error);
        Alert.alert("Google sign-in failed", "Could not complete the Google sign-in link.");
      }
    };

    if (!initialUrlRead.current) {
      initialUrlRead.current = true;
      void handleInitialUrl();
    }

    if (!loading && pendingUrl.current) {
      const queuedUrl = pendingUrl.current;
      pendingUrl.current = null;
      void handleOAuthUrl(queuedUrl);
    }

    const subscription = Linking.addEventListener("url", ({ url }) => {
      void handleOAuthUrl(url);
    });

    return () => {
      mounted = false;
      subscription.remove();
    };
  }, [handleOAuthUrl, loading]);

  return null;
}
