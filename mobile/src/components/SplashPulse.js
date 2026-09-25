import React, { useEffect, useRef } from "react";
import { View, Text, Animated, Easing, StyleSheet } from "react-native";
import { Image } from "expo-image";
import { LinearGradient } from "expo-linear-gradient";
import { colors, gradient } from "../theme";

const ICON = require("../../assets/eventvexa-icon.png");

export default function SplashPulse({ label = "Loading EventVexa…" }) {
  const pulse = useRef(new Animated.Value(0)).current;
  const fade = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    Animated.timing(fade, { toValue: 1, duration: 500, useNativeDriver: true }).start();
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(pulse, { toValue: 1, duration: 900, easing: Easing.inOut(Easing.ease), useNativeDriver: true }),
        Animated.timing(pulse, { toValue: 0, duration: 900, easing: Easing.inOut(Easing.ease), useNativeDriver: true }),
      ])
    );
    loop.start();
    return () => loop.stop();
  }, [pulse, fade]);

  const iconScale = pulse.interpolate({ inputRange: [0, 1], outputRange: [1, 1.08] });
  const glowScale = pulse.interpolate({ inputRange: [0, 1], outputRange: [0.9, 1.45] });
  const glowOpacity = pulse.interpolate({ inputRange: [0, 1], outputRange: [0.18, 0.5] });

  return (
    <View style={styles.root} testID="splash-pulse">
      <View style={styles.center}>
        <Animated.View style={[styles.glow, { opacity: glowOpacity, transform: [{ scale: glowScale }] }]}>
          <LinearGradient
            colors={[gradient[0], gradient[1], gradient[2]]}
            start={{ x: 0, y: 0 }}
            end={{ x: 1, y: 1 }}
            style={styles.glowFill}
          />
        </Animated.View>
        <Animated.View style={{ opacity: fade, transform: [{ scale: iconScale }] }}>
          <Image source={ICON} style={styles.icon} contentFit="contain" />
        </Animated.View>
        <Animated.Text style={[styles.word, { opacity: fade }]}>EventVexa</Animated.Text>
      </View>
      {label ? <Text style={styles.label}>{label}</Text> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg, alignItems: "center", justifyContent: "center" },
  center: { alignItems: "center", justifyContent: "center" },
  glow: { position: "absolute", top: -6, width: 220, height: 220, borderRadius: 110, overflow: "hidden" },
  glowFill: { flex: 1, borderRadius: 110 },
  icon: { width: 140, height: 74 },
  word: { color: colors.text, fontSize: 26, fontWeight: "800", letterSpacing: 0.5, marginTop: 18 },
  label: { color: colors.muted, fontSize: 13, position: "absolute", bottom: 56 },
});
