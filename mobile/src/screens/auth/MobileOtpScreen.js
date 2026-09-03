import React, { useState, useMemo } from "react";
import { View, Text, StyleSheet } from "react-native";
import { WebView } from "react-native-webview";
import { useAuth } from "../../context/AuthContext";
import { Button, Input, H1, Muted, Overline, Screen, Loading } from "../../components/ui";
import { apiErr } from "../../api/client";
import { MSG91_WIDGET_ID, MSG91_WIDGET_TOKEN } from "../../config";
import { colors, spacing, font } from "../../theme";

function widgetHtml(identifier) {
  const wid = JSON.stringify(String(MSG91_WIDGET_ID || ""));
  const tok = JSON.stringify(String(MSG91_WIDGET_TOKEN || ""));
  const phone = JSON.stringify(String(identifier || ""));
  return `<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"/>
  <style>html,body{margin:0;background:#0A0A0B;color:#fff;font-family:sans-serif}#msg91-widget{padding:8px}</style></head>
  <body><div id="msg91-widget"></div>
  <script>
    var send=function(m){ if(window.ReactNativeWebView){window.ReactNativeWebView.postMessage(JSON.stringify(m));} };
    var getToken=function(v){ if(!v||typeof v!=='object')return null; var ks=['access_token','access-token','accessToken']; for(var i=0;i<ks.length;i++){ if(typeof v[ks[i]]==='string'&&v[ks[i]])return v[ks[i]]; } for(var k in v){ var n=getToken(v[k]); if(n)return n; } return null; };
    var configuration={ widgetId:${wid}, tokenAuth:${tok}, identifier:${phone}, exposeMethods:false,
      success:function(data){ var t=getToken(data); if(t){send({type:'MSG91_SUCCESS',access_token:t});} else {send({type:'MSG91_ERROR',error:'No access token in response'});} },
      failure:function(err){ send({type:'MSG91_ERROR',error:'OTP verification failed'}); } };
  </script>
  <script src="https://verify.msg91.com/otp-provider.js" onload="initSendOTP(configuration)"></script>
  </body></html>`;
}

export default function MobileOtpScreen() {
  const { msg91Verify } = useAuth();
  const [phone, setPhone] = useState("");
  const [showWidget, setShowWidget] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const html = useMemo(() => widgetHtml(phone.replace(/^\+/, "").replace(/\D/g, "")), [phone, showWidget]);

  const verify = async (token) => {
    setBusy(true); setErr("");
    try { await msg91Verify(token); }
    catch (e) { setErr(apiErr(e)); setShowWidget(false); }
    finally { setBusy(false); }
  };

  const onMessage = (e) => {
    try {
      const m = JSON.parse(e.nativeEvent.data);
      if (m.type === "MSG91_SUCCESS" && m.access_token) verify(m.access_token);
      else if (m.type === "MSG91_ERROR") { setErr(m.error || "OTP failed"); setShowWidget(false); }
    } catch {}
  };

  if (busy) return <Screen><Loading label="Signing you in…" /></Screen>;

  if (showWidget) {
    return (
      <Screen edges={["top", "left", "right", "bottom"]} style={{ padding: 0, flex: 1 }}>
        <WebView
          originWhitelist={["*"]}
          source={{ html }}
          onMessage={onMessage}
          javaScriptEnabled
          domStorageEnabled
          incognito
          startInLoadingState
          renderLoading={() => <Loading />}
          style={{ backgroundColor: colors.bg }}
        />
        <Button title="Cancel" variant="ghost" onPress={() => setShowWidget(false)} style={{ margin: 12 }} />
      </Screen>
    );
  }

  return (
    <Screen style={{ paddingTop: spacing(14) }}>
      <Overline>Mobile OTP</Overline>
      <H1 style={{ marginTop: 6, marginBottom: 8 }}>Sign in with your phone</H1>
      <Muted style={{ marginBottom: 20 }}>Enter your registered mobile number to receive an OTP via SMS.</Muted>
      {err ? <View style={styles.errBox}><Text style={styles.errTxt}>{err}</Text></View> : null}
      <Input testID="mobile-input" icon="call-outline" placeholder="+91 98765 43210" value={phone} onChangeText={setPhone} keyboardType="phone-pad" />
      <Button testID="mobile-send" title="Send OTP" onPress={() => { setErr(""); setShowWidget(true); }} disabled={phone.replace(/\D/g, "").length < 10} style={{ marginTop: 18 }} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  errBox: { backgroundColor: colors.danger + "22", borderRadius: 12, padding: 12, marginBottom: 12 },
  errTxt: { color: colors.danger, fontSize: font.small },
});
