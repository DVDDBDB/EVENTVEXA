import React, { useEffect } from "react";
import { Alert } from "react-native";
import * as WebBrowser from "expo-web-browser";
import * as AuthSession from "expo-auth-session";
import * as Crypto from "expo-crypto";
import { Button } from "./ui";
import { useAuth } from "../context/AuthContext";
import { apiErr } from "../api/client";
import { GOOGLE_CLIENT_ID, GOOGLE_ANDROID_CLIENT_ID, GOOGLE_IOS_CLIENT_ID } from "../config";
import { Platform } from "react-native";

WebBrowser.maybeCompleteAuthSession();

export default function GoogleButton({ role = "customer" }) {
  const { googleIdToken } = useAuth();
  const discovery = AuthSession.useAutoDiscovery("https://accounts.google.com");

  const clientId =
    (Platform.OS === "ios" && GOOGLE_IOS_CLIENT_ID) ? GOOGLE_IOS_CLIENT_ID :
    (Platform.OS === "android" && GOOGLE_ANDROID_CLIENT_ID) ? GOOGLE_ANDROID_CLIENT_ID :
    GOOGLE_CLIENT_ID;

  const redirectUri = AuthSession.makeRedirectUri({ scheme: "eventra", path: "oauth" });

  const [request, response, promptAsync] = AuthSession.useAuthRequest(
    {
      clientId,
      redirectUri,
      responseType: AuthSession.ResponseType.IdToken,
      scopes: ["openid", "profile", "email"],
      usePKCE: false,
      extraParams: { nonce: Crypto.randomUUID ? Crypto.randomUUID() : String(Date.now()) },
    },
    discovery
  );

  useEffect(() => {
    if (response?.type !== "success") {
      if (response?.type === "error") Alert.alert("Google sign-in failed", "Please try again.");
      return;
    }
    const idToken = response.params?.id_token;
    if (!idToken) { Alert.alert("Google sign-in failed", "No ID token returned."); return; }
    (async () => {
      try { await googleIdToken(idToken, role); }
      catch (e) { Alert.alert("Sign-in failed", apiErr(e)); }
    })();
  }, [response]);

  const onPress = () => {
    if (!request) { Alert.alert("Google", "Google sign-in is still initialising. Please try again."); return; }
    promptAsync();
  };

  return <Button testID="login-google" title="Continue with Google" variant="outline" icon="logo-google" onPress={onPress} disabled={!request} />;
}
