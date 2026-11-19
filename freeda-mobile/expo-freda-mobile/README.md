# Welcome to your Expo app 👋

## Installable development builds

An APK is Android-only. To install this app on an iPhone with a free Apple ID, build and sign it locally with Xcode's Personal Team; EAS cloud builds for physical iPhones require paid Apple Developer signing. Apple's free provisioning profiles expire after 7 days, so reinstall from Xcode when the app stops launching.

1. Install the full Xcode app from the Mac App Store and open it once. In Xcode Settings > Accounts, sign in with the Apple ID and add the Personal Team.
2. Install the iOS development client dependency and connect/unlock the iPhone with Developer Mode enabled:

   ```sh
   npx expo install expo-dev-client
   npm run ios:device
   ```

3. Select the connected iPhone when prompted. If signing asks for a team, choose the Apple ID's Personal Team. Xcode installs and launches the development build. Start or reconnect its JavaScript server with `npx expo start`.

For an installable Android APK, use the existing cloud preview profile:

```sh
npx eas-cli@latest build --platform android --profile preview
```

The `development` EAS profile also produces an internal Android APK with the Expo development client:

```sh
npx eas-cli@latest build --platform android --profile development
```

This is an [Expo](https://expo.dev) project created with [`create-expo-app`](https://www.npmjs.com/package/create-expo-app).

## Get started

1. Install dependencies

   ```bash
   npm install
   ```

2. Start the app

   ```bash
   npx expo start
   ```

In the output, you'll find options to open the app in a

- [development build](https://docs.expo.dev/develop/development-builds/introduction/)
- [Android emulator](https://docs.expo.dev/workflow/android-studio-emulator/)
- [iOS simulator](https://docs.expo.dev/workflow/ios-simulator/)
- [Expo Go](https://expo.dev/go), a limited sandbox for trying out app development with Expo

You can start developing by editing the files inside the **src/app** directory. This project uses [file-based routing](https://docs.expo.dev/router/introduction).

## Get a fresh project

When you're ready, run:

```bash
npm run reset-project
```

This command will move the starter code to the **example** directory and create a blank **src/app** directory where you can start developing.

### Other setup steps

- To set up ESLint for linting, run `npx expo lint`, or follow our guide on ["Using ESLint and Prettier"](https://docs.expo.dev/guides/using-eslint/)
- If you'd like to set up unit testing, follow our guide on ["Unit Testing with Jest"](https://docs.expo.dev/develop/unit-testing/)
- Learn more about the TypeScript setup in this template in our guide on ["Using TypeScript"](https://docs.expo.dev/guides/typescript/)

## Learn more

To learn more about developing your project with Expo, look at the following resources:

- [Expo documentation](https://docs.expo.dev/): Learn fundamentals, or go into advanced topics with our [guides](https://docs.expo.dev/guides).
- [Learn Expo tutorial](https://docs.expo.dev/tutorial/introduction/): Follow a step-by-step tutorial where you'll create a project that runs on Android, iOS, and the web.

## Join the community

Join our community of developers creating universal apps.

- [Expo on GitHub](https://github.com/expo/expo): View our open source platform and contribute.
- [Discord community](https://chat.expo.dev): Chat with Expo users and ask questions.
