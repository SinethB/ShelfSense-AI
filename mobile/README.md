# ShelfSense mobile

Expo (SDK 58, Expo Router) app for managers on the shop floor: today's figures and alerts, items about to
run out, reorder approvals and the assistant. It talks to the API directly with a bearer token kept in the
device keychain/keystore (`expo-secure-store`).

```bash
cp .env.example .env   # on a phone, set EXPO_PUBLIC_API_URL to your computer's LAN address
npm install
npx expo start
```

Release builds refuse a non-HTTPS API URL. Checks: `npm run typecheck`.
