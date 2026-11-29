import AppKit
import Combine

@MainActor
final class Coordinator: ObservableObject {
    @Published private(set) var location = Preferences.location
    @Published private(set) var paused = Preferences.paused
    @Published private(set) var status = "Waiting for weather."
    @Published private(set) var artwork: URL?
    @Published private var success = Preferences.lastSuccess
    @Published private var operation: Task<Void, Never>?
    private var queuedManual: Bool?
    private var subscriptions = Set<AnyCancellable>()

    var isUpdating: Bool { operation != nil }
    var lastUpdate: Date? { success?.location == location ? success?.date : nil }

    func start() {
        Timer.publish(every: 15 * 60, tolerance: 30, on: .main, in: .common).autoconnect()
            .sink { [weak self] _ in self?.refresh() }.store(in: &subscriptions)
        NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.didWakeNotification)
            .receive(on: RunLoop.main).sink { [weak self] _ in self?.refresh() }.store(in: &subscriptions)
        NotificationCenter.default.publisher(for: NSApplication.didChangeScreenParametersNotification)
            .receive(on: RunLoop.main).sink { [weak self] _ in self?.displayChanged() }.store(in: &subscriptions)
        refresh()
    }

    func stop() {
        subscriptions.removeAll()
        cancelRefresh()
    }

    func save(_ newLocation: Coordinates) {
        guard newLocation != location else { return }
        cancelRefresh()
        Preferences.location = newLocation
        location = newLocation
        artwork = nil // Never reapply a previous location's selection to a new display.
        Preferences.lastSuccess = nil
        success = nil
        status = "Waiting for weather."
        refresh()
    }

    func togglePause() {
        paused.toggle()
        Preferences.paused = paused
        if paused { cancelRefresh() } else { refresh() }
    }

    private func cancelRefresh() {
        queuedManual = nil
        operation?.cancel()
    }

    func refresh(manual: Bool = false) {
        guard let location, manual || !paused else { return }
        if let operation {
            // Join a live refresh. If it was invalidated, start its replacement only after it exits.
            if operation.isCancelled { queuedManual = manual || queuedManual == true }
            return
        }
        operation = Task {
            do { try await update(for: location) }
            catch is CancellationError { /* A new location or pause invalidated this work. */ }
            catch { if !Task.isCancelled { status = error.localizedDescription } }
            operation = nil
            if let manual = queuedManual {
                queuedManual = nil
                refresh(manual: manual)
            }
        }
    }

    private func update(for requested: Coordinates) async throws {
        try Task.checkCancellation()
        _ = try DesktopWallpaper.inspect() // Backend/config failures are not weather failures.
        var filename: String, summary: String
        do {
            let weather = try await WeatherClient.fetch(for: requested)
            filename = Selection.filename(for: weather)
            summary = "\(weather.condition.description), \(weather.temperature.formatted(.number.precision(.fractionLength(0...1)))) °C"
            if weather.condition == .unknown { summary += " (WMO \(weather.code))" }
        } catch is CancellationError { throw CancellationError() }
        catch WeatherFailure.offline {
            try Task.checkCancellation()
            if success?.grantsGrace(at: Date(), for: requested) == true {
                status = "Weather offline. Keeping wallpaper during the one-hour grace period."
                return
            }
            filename = Selection.unavailable
            summary = "Weather offline."
        } catch {
            filename = Selection.indeterminate
            summary = error.localizedDescription
        }
        try Task.checkCancellation()
        guard location == requested else { throw CancellationError() }

        // No suspension from the validity check through apply and success recording.
        let image = try show(filename, summary: summary)
        if image.lastPathComponent != Selection.indeterminate && image.lastPathComponent != Selection.unavailable {
            let record = LastSuccess(location: requested, date: Date())
            Preferences.lastSuccess = record
            success = record
        }
    }

    private func displayChanged() {
        guard !paused, location != nil else { return }
        guard let artwork else {
            refresh()
            return
        }
        do { _ = try show(artwork.lastPathComponent, summary: status) }
        catch { status = error.localizedDescription }
    }

    private func show(_ filename: String, summary: String) throws -> URL {
        // Read immediately before applying: displays and options can change during a request.
        let desktops = try DesktopWallpaper.inspect()
        let image: URL, message: String
        if let url = Artwork.resolve(filename) {
            image = url
            message = summary
        } else if filename != Selection.indeterminate, let fallback = Artwork.resolve(Selection.indeterminate) {
            image = fallback
            message = "Missing artwork: \(filename)"
        } else { throw WallpaperError("Missing artwork: \(filename). No fallback available.") }

        do { try DesktopWallpaper.apply(image, to: desktops) }
        catch {
            // No fallback after a setter failure: rollback may have failed on one or more displays.
            artwork = nil
            throw error
        }
        artwork = image
        status = message
        return image
    }
}
