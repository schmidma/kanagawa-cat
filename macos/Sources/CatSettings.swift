import AppKit
import ServiceManagement
import SwiftUI

@MainActor
struct CatSettings: View {
    @ObservedObject var model: Coordinator
    @State private var latitude = ""
    @State private var longitude = ""
    @State private var loginStatus = SMAppService.mainApp.status
    @State private var loginError: String?

    private var draft: Coordinates? { Coordinates(latitude: latitude, longitude: longitude) }
    private var registered: Bool { loginStatus == .enabled || loginStatus == .requiresApproval }

    private var loginLabel: String {
        switch loginStatus {
        case .enabled: return "Enabled"
        case .notRegistered: return "Off"
        case .requiresApproval: return "Needs approval in Login Items"
        case .notFound: return "App not found"
        @unknown default: return "Unknown status"
        }
    }

    var body: some View {
        Form {
            Section("Weather location") {
                TextField("Latitude", text: $latitude, prompt: Text("-90 to 90"))
                TextField("Longitude", text: $longitude, prompt: Text("-180 to 180"))
                if draft == nil && !(latitude.isEmpty && longitude.isEmpty) {
                    Text("Enter both coordinates in decimal degrees using a decimal point.")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Button("Save Location") {
                    if let draft { model.save(draft) }
                }.disabled(draft == nil || draft == model.location)
                Text("Saved coordinates are sent to [Open-Meteo](https://open-meteo.com/) for weather updates. Weather data: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Section("Launch at login") {
                LabeledContent(loginLabel) {
                    Button(registered ? "Disable" : "Enable") { changeLoginItem() }
                        .disabled(loginStatus == .notFound)
                }
                Button("Open Login Items Settings...") { SMAppService.openSystemSettingsLoginItems() }
                if let loginError { Text(loginError).font(.caption).foregroundStyle(.secondary) }
            }
        }
        .formStyle(.grouped)
        .frame(width: 420)
        .fixedSize(horizontal: false, vertical: true)
        .onAppear {
            latitude = model.location.map { String($0.latitude) } ?? ""
            longitude = model.location.map { String($0.longitude) } ?? ""
            loginStatus = SMAppService.mainApp.status
            NSApp.activate()
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            loginStatus = SMAppService.mainApp.status
        }
    }

    private func changeLoginItem() {
        let service = SMAppService.mainApp
        loginError = nil
        do {
            if service.status == .enabled || service.status == .requiresApproval { try service.unregister() }
            else { try service.register() }
        } catch { loginError = error.localizedDescription }
        loginStatus = service.status
    }
}
