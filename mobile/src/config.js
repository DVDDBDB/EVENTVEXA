import Constants from "expo-constants";

const extra = Constants.expoConfig?.extra || {};

export const API_URL = extra.apiUrl;
export const MSG91_WIDGET_ID = extra.msg91WidgetId;
export const MSG91_WIDGET_TOKEN = extra.msg91WidgetToken;
export const GOOGLE_CLIENT_ID = extra.googleClientId;
export const GOOGLE_ANDROID_CLIENT_ID = extra.googleAndroidClientId;
export const GOOGLE_IOS_CLIENT_ID = extra.googleIosClientId;
