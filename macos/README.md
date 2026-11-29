# Kanagawa Cat for macOS

A native menu-bar app for macOS 14 and later. It uses the same artwork and weather-selection rules as the Linux application, without Python or a separate background service.

## Install from GitHub Actions

The experimental Actions build is universal: it runs on Apple Silicon and Intel Macs with macOS 14 or later.

1. Sign in to GitHub and open the [macOS workflow](https://github.com/schmidma/kanagawa-cat/actions/workflows/macos.yml). Select a recent successful run for the branch and commit you intend to try.
2. Under **Artifacts**, download **Kanagawa-Cat-macOS**. Extract the downloaded archive, then extract the `Kanagawa-Cat.app.zip` inside it.
3. Move `Kanagawa Cat.app` into Applications and open it. Keep it there: desktop wallpapers reference images inside the app bundle.

The build is ad-hoc signed, not signed with an Apple Developer ID or notarized. If macOS blocks it on first launch, proceed only if you explicitly trust the build you downloaded. After trying to open it, go to **System Settings > Privacy & Security**, click **Open Anyway**, and confirm. This [Apple-documented exception](https://support.apple.com/en-us/102445) applies only to this app.

## Build from source

Open `macos/KanagawaCat.xcodeproj` in Xcode 15 or later, select the **KanagawaCat** scheme and **My Mac**, then build. The project uses local ad-hoc signing; an Apple Developer account is not needed for a local build.

Alternatively, from the repository root:

```sh
xcodebuild -project macos/KanagawaCat.xcodeproj -scheme KanagawaCat \
  -configuration Release -derivedDataPath build/macos build
```

Copy `build/macos/Build/Products/Release/Kanagawa Cat.app` to `/Applications` or `~/Applications`, then open it. Keep the app there: desktop wallpapers reference images inside its bundle. The Xcode project bundles the existing `wallpapers/` directory directly, so build from the complete repository checkout.

## Use the app

1. Click the paw icon in the menu bar and open **Settings**.
2. Enter your latitude and longitude in decimal degrees, then **Save Location**. No weather requests are made until a location is saved.
3. Optionally enable **Launch at login**. If approval is needed, open Login Items Settings from the same window. Enable this from the installed app, not a temporary Xcode build.

The app refreshes roughly every 15 minutes while running and when the Mac wakes. It shows the last successful update and supports **Update Now** and **Pause Automatic Updates**. Pause survives a restart; manual updates still work while paused. Quitting stops updates and leaves the current wallpaper in place.

Coordinates are sent to [Open-Meteo](https://open-meteo.com/). Selection uses the weather location's time, not the Mac's time zone, and follows Northern Hemisphere seasons. After a successful update, connection failures keep the wallpaper for up to one hour; afterward the unavailable-weather artwork is used. Invalid weather responses use the indeterminate-weather artwork instead.

The app targets connected displays in the current desktop context and preserves their image-placement settings. Updating every Mission Control Space, the lock screen, and animated wallpapers is not supported. It requires readable current wallpaper files to allow best-effort restoration if an update fails on one display; if inspection fails, choose a static picture in macOS Wallpaper settings first. Partial failures are reported in the menu rather than silently treated as success.

To remove the app, disable launch at login, quit, and select another wallpaper before deleting it. Preferences remain in the `com.schmidma.kanagawa-cat` defaults domain.

## Development

The native implementation lives in `Sources/`; Linux code and its installer are independent. The Xcode project references the shared artwork, license notices, and `tests/fixtures/clear-day.json` without copying them into this directory.

Run the native tests with **Product > Test**, or from the repository root:

```sh
xcodebuild -project macos/KanagawaCat.xcodeproj -scheme KanagawaCat \
  -destination 'platform=macOS' -derivedDataPath build/macos test
```

The unhosted test target exercises weather parsing, selection, and offline grace without launching the app or changing the desktop. GUI behavior, display changes, sleep/wake, and login-item approval require a logged-in Mac and are not covered by these tests.

The macOS version and build number are in `Info.plist`. Public distribution needs a separate signing and notarization workflow; the local signing configuration is not a distribution setup.
