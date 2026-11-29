import CoreFoundation
import Foundation

struct InvalidWeather: LocalizedError {
    let field: String
    init(_ field: String) { self.field = field }
    var errorDescription: String? { "Invalid Open-Meteo field: \(field)" }
}

enum WeatherParser {
    typealias Object = [String: Any]

    static func parse(_ payload: Object) throws -> Weather {
        guard let offset = payload["utc_offset_seconds"] as? NSNumber,
              CFGetTypeID(offset) != CFBooleanGetTypeID(),
              !["f", "d"].contains(String(cString: offset.objCType)),
              (-50400...50400).contains(offset.doubleValue),
              let zone = TimeZone(secondsFromGMT: offset.intValue) else { throw InvalidWeather("utc_offset_seconds") }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone

        // DateFormatter can normalize invalid dates or accept variable-width fields even in strict mode.
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.calendar = calendar
        formatter.timeZone = zone
        formatter.dateFormat = "yyyy-MM-dd'T'HH:mm"
        formatter.isLenient = false
        func timestamp(_ value: Any?, _ field: String) throws -> Date {
            guard let text = value as? String, text.utf8.count == 16,
                  let date = formatter.date(from: text), formatter.string(from: date) == text else {
                throw InvalidWeather(field)
            }
            return date
        }

        guard let current = payload["current"] as? Object else { throw InvalidWeather("current") }
        let now = try timestamp(current["time"], "current.time")
        func measured(_ key: String) throws -> Double { try number(current[key], "current.\(key)") }
        guard let code = Int(exactly: try measured("weather_code")) else { throw InvalidWeather("current.weather_code") }
        let isDay = try daylight(current["is_day"])

        guard let hourly = payload["hourly"] as? Object, let times = hourly["time"] as? [Any] else {
            throw InvalidWeather("hourly.time")
        }
        func hourlyNumber(_ key: String, _ index: Int) throws -> Double {
            let field = "hourly.\(key)[\(index)]"
            guard let values = hourly[key] as? [Any], values.indices.contains(index) else { throw InvalidWeather(field) }
            return try number(values[index], field)
        }
        var nearest: Int?
        var nearestDelta = Double.infinity
        var coversHistory = false
        var rainRecently = false
        for (i, value) in times.enumerated() {
            let delta = try timestamp(value, "hourly.time[\(i)]").timeIntervalSince(now)
            if abs(delta) <= 90 * 60 && abs(delta) < nearestDelta {
                nearest = i
                nearestDelta = abs(delta)
            }
            if delta <= -3 * 3600 { coversHistory = true }
            if (-10800...0).contains(delta) {
                let rain = try hourlyNumber("rain", i) + hourlyNumber("showers", i)
                if rain > 0.1 { rainRecently = true }
            }
        }
        guard let nearest else { throw InvalidWeather("hourly.time (no matching hour)") }
        guard coversHistory else { throw InvalidWeather("hourly.time (incomplete rain history)") }

        guard let daily = payload["daily"] as? Object, let days = daily["time"] as? [String] else {
            throw InvalidWeather("daily.time")
        }
        func column(_ key: String) throws -> [Any] {
            guard let values = daily[key] as? [Any], values.count == days.count else { throw InvalidWeather("daily.\(key)") }
            return values
        }
        let sunrise = try column("sunrise"), sunset = try column("sunset"), duration = try column("daylight_duration")
        var sunrises: [Date] = [], sunsets: [Date] = []
        var hasToday = false
        for (i, day) in days.enumerated() {
            let midnight = try timestamp(day + "T00:00", "daily.time[\(i)]")
            if calendar.isDate(now, inSameDayAs: midnight) { hasToday = true }
            let seconds = try number(duration[i], "daily.daylight_duration[\(i)]")
            guard (0...86400).contains(seconds) else { throw InvalidWeather("daily.daylight_duration[\(i)]") }
            func event(_ value: Any, _ key: String) throws -> Date? {
                if value is NSNull { return nil }
                let field = "daily.\(key)[\(i)]"
                let date = try timestamp(value, field)
                guard (0..<172800).contains(date.timeIntervalSince(midnight)) else { throw InvalidWeather(field) }
                return seconds == 0 || seconds == 86400 ? nil : date
            }
            if let rise = try event(sunrise[i], "sunrise") { sunrises.append(rise) }
            if let set = try event(sunset[i], "sunset") { sunsets.append(set) }
        }
        guard hasToday else { throw InvalidWeather("daily.time (missing local date)") }

        return try Weather(time: now, calendar: calendar, code: code, isDay: isDay, sunrises: sunrises, sunsets: sunsets,
                           temperature: measured("temperature_2m"), cloud: measured("cloud_cover"),
                           lowCloud: hourlyNumber("cloud_cover_low", nearest), visibility: hourlyNumber("visibility", nearest),
                           humidity: measured("relative_humidity_2m"), wind: measured("wind_speed_10m"),
                           gust: measured("wind_gusts_10m"), precipitation: measured("precipitation"), rain: measured("rain"),
                           showers: measured("showers"), snowfall: measured("snowfall"), snowDepth: measured("snow_depth"),
                           rainRecently: rainRecently)
    }

    private static func number(_ value: Any?, _ field: String) throws -> Double {
        let parsed: Double?
        if let n = value as? NSNumber {
            guard CFGetTypeID(n) != CFBooleanGetTypeID() else { throw InvalidWeather(field) }
            parsed = n.doubleValue
        } else if let s = value as? String {
            let text = s.trimmingCharacters(in: .whitespacesAndNewlines)
            guard text.allSatisfy({ "0123456789.eE+-".contains($0) }) else { throw InvalidWeather(field) }
            parsed = Double(text)
        } else { parsed = nil }
        guard let parsed, parsed.isFinite else { throw InvalidWeather(field) }
        return parsed
    }

    private static func daylight(_ value: Any?) throws -> Bool {
        if let n = value as? NSNumber {
            if n.doubleValue == 0 { return false }
            if n.doubleValue == 1 { return true }
        } else if let s = value as? String {
            switch s.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() {
            case "0", "false": return false
            case "1", "true": return true
            default: break
            }
        }
        throw InvalidWeather("current.is_day")
    }
}
