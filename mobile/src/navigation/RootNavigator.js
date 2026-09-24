import React from "react";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { createBottomTabNavigator } from "@react-navigation/bottom-tabs";
import { Ionicons } from "@expo/vector-icons";

import { useAuth } from "../context/AuthContext";
import { colors } from "../theme";
import { Loading } from "../components/ui";
import { View } from "react-native";

import LoginScreen from "../screens/auth/LoginScreen";
import RegisterScreen from "../screens/auth/RegisterScreen";
import OtpScreen from "../screens/auth/OtpScreen";
import MobileOtpScreen from "../screens/auth/MobileOtpScreen";

import DiscoverScreen from "../screens/customer/DiscoverScreen";
import EventDetailScreen from "../screens/customer/EventDetailScreen";
import BookingScreen from "../screens/customer/BookingScreen";
import PaymentWebView from "../screens/customer/PaymentWebView";
import BookingSuccessScreen from "../screens/customer/BookingSuccessScreen";
import TicketsScreen from "../screens/customer/TicketsScreen";
import TicketDetailScreen from "../screens/customer/TicketDetailScreen";
import BookingsScreen from "../screens/customer/BookingsScreen";
import NotificationsScreen from "../screens/customer/NotificationsScreen";
import ProfileScreen from "../screens/ProfileScreen";

import OrgDashboardScreen from "../screens/organizer/OrgDashboardScreen";
import OrgEventsScreen from "../screens/organizer/OrgEventsScreen";
import OrgEventEditor from "../screens/organizer/OrgEventEditor";
import OrgAnalyticsScreen from "../screens/organizer/OrgAnalyticsScreen";

import AdminDashboardScreen from "../screens/admin/AdminDashboardScreen";
import AdminUsersScreen from "../screens/admin/AdminUsersScreen";
import AdminEventsScreen from "../screens/admin/AdminEventsScreen";
import AdminEmailsScreen from "../screens/admin/AdminEmailsScreen";

const Stack = createNativeStackNavigator();
const Tab = createBottomTabNavigator();

const stackOpts = { headerStyle: { backgroundColor: colors.bg }, headerTintColor: colors.text, headerShadowVisible: false, contentStyle: { backgroundColor: colors.bg } };

const tabOpts = ({ route }, icons) => ({
  headerShown: false,
  tabBarStyle: { backgroundColor: colors.surface, borderTopColor: colors.border, height: 62, paddingBottom: 8, paddingTop: 6 },
  tabBarActiveTintColor: colors.primary,
  tabBarInactiveTintColor: colors.faint,
  tabBarLabelStyle: { fontSize: 11, fontWeight: "600" },
  tabBarIcon: ({ color, size }) => <Ionicons name={icons[route.name] || "ellipse"} size={size - 2} color={color} />,
});

function AuthStack() {
  return (
    <Stack.Navigator screenOptions={{ ...stackOpts, headerShown: false }}>
      <Stack.Screen name="Login" component={LoginScreen} />
      <Stack.Screen name="Register" component={RegisterScreen} options={{ headerShown: true, title: "" }} />
      <Stack.Screen name="Otp" component={OtpScreen} options={{ headerShown: true, title: "" }} />
      <Stack.Screen name="MobileOtp" component={MobileOtpScreen} options={{ headerShown: true, title: "Mobile OTP" }} />
    </Stack.Navigator>
  );
}

function DiscoverStack() {
  return (
    <Stack.Navigator screenOptions={stackOpts}>
      <Stack.Screen name="DiscoverHome" component={DiscoverScreen} options={{ headerShown: false }} />
      <Stack.Screen name="EventDetail" component={EventDetailScreen} options={{ headerShown: false }} />
      <Stack.Screen name="Booking" component={BookingScreen} options={{ title: "Checkout" }} />
      <Stack.Screen name="Payment" component={PaymentWebView} options={{ title: "Payment", headerShown: false }} />
      <Stack.Screen name="BookingSuccess" component={BookingSuccessScreen} options={{ headerShown: false, gestureEnabled: false }} />
    </Stack.Navigator>
  );
}

function TicketsStack() {
  return (
    <Stack.Navigator screenOptions={stackOpts}>
      <Stack.Screen name="TicketsHome" component={TicketsScreen} options={{ headerShown: false }} />
      <Stack.Screen name="TicketDetail" component={TicketDetailScreen} options={{ title: "Ticket" }} />
    </Stack.Navigator>
  );
}

function CustomerTabs() {
  const icons = { DiscoverTab: "compass", TicketsTab: "ticket", BookingsTab: "receipt", AlertsTab: "notifications", ProfileTab: "person" };
  return (
    <Tab.Navigator screenOptions={(p) => tabOpts(p, icons)}>
      <Tab.Screen name="DiscoverTab" component={DiscoverStack} options={{ title: "Discover" }} />
      <Tab.Screen name="TicketsTab" component={TicketsStack} options={{ title: "Tickets" }} />
      <Tab.Screen name="BookingsTab" component={BookingsScreen} options={{ title: "Bookings" }} />
      <Tab.Screen name="AlertsTab" component={NotificationsScreen} options={{ title: "Alerts" }} />
      <Tab.Screen name="ProfileTab" component={ProfileScreen} options={{ title: "Profile" }} />
    </Tab.Navigator>
  );
}

function OrgEventsStack() {
  return (
    <Stack.Navigator screenOptions={stackOpts}>
      <Stack.Screen name="OrgEventsHome" component={OrgEventsScreen} options={{ headerShown: false }} />
      <Stack.Screen name="OrgEventEditor" component={OrgEventEditor} options={{ title: "Event" }} />
    </Stack.Navigator>
  );
}

function OrganizerTabs() {
  const icons = { OrgDash: "grid", OrgEvents: "calendar", OrgAnalytics: "bar-chart", OrgAlerts: "notifications", ProfileTab: "person" };
  return (
    <Tab.Navigator screenOptions={(p) => tabOpts(p, icons)}>
      <Tab.Screen name="OrgDash" component={OrgDashboardScreen} options={{ title: "Dashboard" }} />
      <Tab.Screen name="OrgEvents" component={OrgEventsStack} options={{ title: "Events" }} />
      <Tab.Screen name="OrgAnalytics" component={OrgAnalyticsScreen} options={{ title: "Analytics" }} />
      <Tab.Screen name="OrgAlerts" component={NotificationsScreen} options={{ title: "Alerts" }} />
      <Tab.Screen name="ProfileTab" component={ProfileScreen} options={{ title: "Profile" }} />
    </Tab.Navigator>
  );
}

function AdminTabs() {
  const icons = { AdminDash: "speedometer", AdminUsers: "people", AdminEvents: "calendar", AdminEmails: "mail", ProfileTab: "person" };
  return (
    <Tab.Navigator screenOptions={(p) => tabOpts(p, icons)}>
      <Tab.Screen name="AdminDash" component={AdminDashboardScreen} options={{ title: "Overview" }} />
      <Tab.Screen name="AdminUsers" component={AdminUsersScreen} options={{ title: "Users" }} />
      <Tab.Screen name="AdminEvents" component={AdminEventsScreen} options={{ title: "Events" }} />
      <Tab.Screen name="AdminEmails" component={AdminEmailsScreen} options={{ title: "Emails" }} />
      <Tab.Screen name="ProfileTab" component={ProfileScreen} options={{ title: "Profile" }} />
    </Tab.Navigator>
  );
}

export default function RootNavigator() {
  const { user, loading } = useAuth();
  if (loading) return <View style={{ flex: 1, backgroundColor: colors.bg }}><Loading label="Loading EventVexa…" /></View>;
  if (!user) return <AuthStack />;
  if (user.role === "organizer") return <OrganizerTabs />;
  if (user.role === "admin") return <AdminTabs />;
  return <CustomerTabs />;
}
