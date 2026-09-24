import React, { useRef } from "react";
import { Alert } from "react-native";
import { WebView } from "react-native-webview";
import api, { apiErr } from "../../api/client";
import { Screen, Loading } from "../../components/ui";
import { colors } from "../../theme";

function checkoutHtml(order) {
  const o = JSON.stringify(order);
  return `<!doctype html><html><head>
  <meta name="viewport" content="width=device-width,initial-scale=1"/>
  <style>html,body{margin:0;background:#0A0A0B}#s{color:#fff;text-align:center;padding:40px;font:16px sans-serif}</style>
  </head><body><div id="s">Opening secure checkout…</div>
  <script src="https://checkout.razorpay.com/v1/checkout.js"></script>
  <script>(function(){
    var order=${o};
    function send(m){ window.ReactNativeWebView.postMessage(JSON.stringify(m)); }
    if(!window.Razorpay){ send({type:'error',description:'Razorpay failed to load'}); return; }
    var rzp=new Razorpay({
      key:order.key_id, amount:order.amount, currency:order.currency, order_id:order.order_id,
      name:'EventVexa', description:'Ticket booking', theme:{color:'#E63946'},
      handler:function(r){ send({type:'success',payment_id:r.razorpay_payment_id,order_id:r.razorpay_order_id,signature:r.razorpay_signature}); },
      modal:{ confirm_close:true, ondismiss:function(){ send({type:'dismissed'}); } }
    });
    rzp.on('payment.failed',function(r){ send({type:'error',description:(r.error&&r.error.description)||'Payment failed'}); });
    rzp.open();
  })();</script></body></html>`;
}

export default function PaymentWebView({ route, navigation }) {
  const { order, bookingBody } = route.params;
  const handled = useRef(false);

  const onMessage = async (e) => {
    if (handled.current) return;
    let m;
    try { m = JSON.parse(e.nativeEvent.data); } catch { return; }
    if (m.type === "success") {
      handled.current = true;
      try {
        const { data } = await api.post("/bookings", {
          ...bookingBody,
          razorpay_order_id: m.order_id,
          razorpay_payment_id: m.payment_id,
          razorpay_signature: m.signature,
        });
        navigation.replace("BookingSuccess", { booking: data });
      } catch (err) {
        Alert.alert("Payment", `Payment received but confirmation failed: ${apiErr(err)}`, [
          { text: "OK", onPress: () => navigation.goBack() },
        ]);
      }
    } else if (m.type === "error") {
      Alert.alert("Payment failed", m.description || "Please try again.", [{ text: "OK", onPress: () => navigation.goBack() }]);
    } else if (m.type === "dismissed") {
      navigation.goBack();
    }
  };

  return (
    <Screen edges={["top", "left", "right", "bottom"]} style={{ padding: 0, flex: 1 }}>
      <WebView
        originWhitelist={["*"]}
        source={{ html: checkoutHtml(order) }}
        onMessage={onMessage}
        javaScriptEnabled
        domStorageEnabled
        startInLoadingState
        renderLoading={() => <Loading label="Preparing payment…" />}
        onError={() => Alert.alert("Payment", "Checkout could not load.")}
        style={{ backgroundColor: colors.bg }}
      />
    </Screen>
  );
}
