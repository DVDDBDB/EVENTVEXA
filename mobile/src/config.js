import Constants from "expo-constants";

const extra = Constants.expoConfig?.extra || {};

export const API_URL = extra.apiUrl;
export const GOOGLE_CLIENT_ID = extra.googleClientId;
export const GOOGLE_ANDROID_CLIENT_ID = extra.googleAndroidClientId;
export const GOOGLE_IOS_CLIENT_ID = extra.googleIosClientId;
