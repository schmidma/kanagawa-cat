import AppKit

struct WallpaperError: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

@MainActor
enum DesktopWallpaper {
    struct Desktop {
        let screen: NSScreen
        let original: URL
        let options: [NSWorkspace.DesktopImageOptionKey: Any]
    }

    static func inspect() throws -> [Desktop] {
        let screens = NSScreen.screens
        guard !screens.isEmpty else { throw WallpaperError("No displays available.") }
        return try screens.map { screen in
            // Not every macOS wallpaper has a restorable file URL. Don't start a partial transaction.
            guard let url = NSWorkspace.shared.desktopImageURL(for: screen), url.isFileURL,
                  (try? url.resolvingSymlinksInPath().resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true,
                  FileManager.default.isReadableFile(atPath: url.path),
                  let options = NSWorkspace.shared.desktopImageOptions(for: screen) else {
                throw WallpaperError("Can't read the wallpaper on \(screen.localizedName).")
            }
            return Desktop(screen: screen, original: url, options: options)
        }
    }

    static func apply(_ image: URL, to desktops: [Desktop]) throws {
        var attempted: [Desktop] = []
        for desktop in desktops where desktop.original.standardizedFileURL != image.standardizedFileURL {
            // A throwing setter does not guarantee that this display stayed unchanged.
            attempted.append(desktop)
            do {
                try NSWorkspace.shared.setDesktopImageURL(image, for: desktop.screen, options: desktop.options)
            } catch {
                var message = "Couldn't set wallpaper on \(desktop.screen.localizedName): \(error.localizedDescription)"
                for prior in attempted.reversed() {
                    do { try NSWorkspace.shared.setDesktopImageURL(prior.original, for: prior.screen, options: prior.options) }
                    catch { message += " Rollback failed on \(prior.screen.localizedName): \(error.localizedDescription)" }
                }
                throw WallpaperError(message)
            }
        }
    }
}

enum Artwork {
    static func resolve(_ filename: String) -> URL? {
        guard let url = Bundle.main.url(forResource: filename, withExtension: nil, subdirectory: "wallpapers"),
              (try? url.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true else { return nil }
        return url
    }
}
