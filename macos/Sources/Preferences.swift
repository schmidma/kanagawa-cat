import Foundation

struct Coordinates: Equatable {
    let latitude, longitude: Double

    init?(latitude: String, longitude: String) {
        guard let lat = Double(latitude.trimmingCharacters(in: .whitespacesAndNewlines)), (-90...90).contains(lat),
              let lon = Double(longitude.trimmingCharacters(in: .whitespacesAndNewlines)), (-180...180).contains(lon) else { return nil }
        self.latitude = lat
        self.longitude = lon
    }

    fileprivate var values: [String] { [String(latitude), String(longitude)] }
    fileprivate init?(_ values: [String]?) {
        guard let values, values.count == 2 else { return nil }
        self.init(latitude: values[0], longitude: values[1])
    }
}

struct LastSuccess {
    let location: Coordinates
    let date: Date

    func grantsGrace(at now: Date, for currentLocation: Coordinates) -> Bool {
        location == currentLocation && (0..<3600).contains(now.timeIntervalSince(date))
    }
}

enum Preferences {
    private static let defaults = UserDefaults.standard
    static var location: Coordinates? {
        get { Coordinates(defaults.stringArray(forKey: "coordinates")) }
        set { defaults.set(newValue?.values, forKey: "coordinates") }
    }
    static var paused: Bool {
        get { defaults.bool(forKey: "paused") }
        set { defaults.set(newValue, forKey: "paused") }
    }
    static var lastSuccess: LastSuccess? {
        get {
            guard let record = defaults.dictionary(forKey: "lastSuccess"), let date = record["date"] as? Date,
                  let location = Coordinates(record["coordinates"] as? [String]) else { return nil }
            return LastSuccess(location: location, date: date)
        }
        set {
            if let newValue {
                defaults.set(["date": newValue.date, "coordinates": newValue.location.values] as [String: Any], forKey: "lastSuccess")
            } else { defaults.removeObject(forKey: "lastSuccess") }
        }
    }
}
