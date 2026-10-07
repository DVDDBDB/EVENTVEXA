import { useCallback, useEffect, useRef, useState } from "react";
import { AppState } from "react-native";
import { useFocusEffect } from "@react-navigation/native";

// Unified mobile refresh: runs the loader when the screen gains focus and when
// the app returns from background to foreground. Also returns refreshing +
// onRefresh to wire pull-to-refresh (RefreshControl). Keeps existing data on error.
export function useAutoRefresh(loader, { focus = true, foreground = true } = {}) {
  const [refreshing, setRefreshing] = useState(false);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;
  const busy = useRef(false);

  const run = useCallback(async (manual = false) => {
    if (busy.current) return;
    busy.current = true;
    if (manual) setRefreshing(true);
    try {
      await loaderRef.current();
    } catch (e) {
      // keep existing displayed data; page shows its own error/toast
    } finally {
      busy.current = false;
      setRefreshing(false);
    }
  }, []);

  useFocusEffect(
    useCallback(() => {
      if (focus) run(false);
    }, [run, focus])
  );

  useEffect(() => {
    if (!foreground) return;
    const sub = AppState.addEventListener("change", (s) => {
      if (s === "active") run(false);
    });
    return () => sub.remove();
  }, [run, foreground]);

  return { refreshing, onRefresh: useCallback(() => run(true), [run]) };
}
