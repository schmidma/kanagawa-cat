import AppKit
import SwiftUI

@main
@MainActor
struct KanagawaCatApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate

    var body: some Scene {
        MenuBarExtra("Kanagawa Cat", systemImage: "pawprint.fill") {
            CatMenu(model: delegate.model)
        }
        Settings { CatSettings(model: delegate.model) }
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    let model = Coordinator()

    func applicationDidFinishLaunching(_ notification: Notification) { model.start() }
    func applicationWillTerminate(_ notification: Notification) { model.stop() }
}

@MainActor
private struct CatMenu: View {
    @ObservedObject var model: Coordinator

    var body: some View {
        Text(model.location == nil ? "Set a location in Settings." : model.status)
        if let artwork = model.artwork { Text(artwork.lastPathComponent) }
        if let date = model.lastUpdate {
            Text("Last successful update: \(date.formatted(date: .abbreviated, time: .shortened))")
        } else { Text("Last successful update: Never") }
        Divider()
        Button(model.isUpdating ? "Updating..." : "Update Now") { model.refresh(manual: true) }
            .disabled(model.isUpdating || model.location == nil)
        Button(model.paused ? "Resume Automatic Updates" : "Pause Automatic Updates") { model.togglePause() }
        Divider()
        SettingsLink { Text("Settings...") }.keyboardShortcut(",")
        Button("Quit Kanagawa Cat") { NSApp.terminate(nil) }.keyboardShortcut("q")
    }
}
