import Foundation

enum Selection {
    static let indeterminate = "indeterminate-weather.png"
    static let unavailable = "weather-unavailable.png"

    private struct Sunlight {
        let morning, golden, dusk: Bool
        init(_ weather: Weather) {
            func sinceNearest(_ events: [Date]) -> TimeInterval? {
                let distances = events.map { weather.time.timeIntervalSince($0) }
                return distances.min { abs($0) < abs($1) }
            }
            morning = sinceNearest(weather.sunrises).map { (0..<10800).contains($0) } ?? false
            let sinceSunset = sinceNearest(weather.sunsets)
            golden = sinceSunset.map { (-10800 ..< -3600).contains($0) } ?? false
            dusk = sinceSunset.map { (-3600..<3600).contains($0) } ?? false
        }
    }

    // WMO sky severity is a floor; measured cloud can upgrade it but never downgrade it.
    private static func sky(_ reported: Sky, _ w: Weather) -> Sky {
        let measured: Sky
        if w.cloud > 90 || w.lowCloud > 70 { measured = .overcast }
        else if w.cloud > 65 { measured = .partlyCloudy }
        else if w.cloud > 20 { measured = .mainlyClear }
        else { measured = .clear }
        return reported.rawValue >= measured.rawValue ? reported : measured
    }

    static func filename(for w: Weather) -> String {
        let day = w.isDay, sun = Sunlight(w)
        let condition = w.condition
        if condition == .unknown { return indeterminate }
        if condition == .rimeFog { return day ? "rime-freezing-fog-day.png" : "rime-freezing-fog-night.png" }

        if w.isDry {
            if w.visibility <= 1000 {
                if sun.dusk { return "foggy-dusk.png" }
                return day ? "dense-fog-day.png" : "dense-fog-night.png"
            }
            if day && sun.morning && w.visibility <= 5000 { return "pale-misty-morning.png" }
        }

        let intensity = max(w.precipitation, w.rain, w.showers)
        switch condition {
        case .sky(let reported):
            let effective = sky(reported, w)
            let cloudyNight = effective == .overcast || effective == .partlyCloudy
            if w.isDry && w.snowDepth >= 0.01 {
                if sun.dusk { return "snowy-dusk.png" }
                if day { return effective == .overcast ? "snowy-overcast-day.png" : "snowy-clear-day.png" }
                return cloudyNight ? "snowy-cloudy-night.png" : "snowy-clear-night.png"
            }
            if w.isDry && w.rainRecently {
                if sun.dusk { return "wet-dusk.png" }
                if day { return effective == .overcast ? "wet-overcast-day.png" : "sunbreak-after-rain.png" }
                return cloudyNight ? "wet-cloudy-night.png" : "wet-clear-night.png"
            }
            if sun.dusk { return effective == .overcast ? "cloudy-dusk.png" : "warm-dusk.png" }
            return skyScene(effective, w, sun)
        case .fog:
            if sun.dusk { return "foggy-dusk.png" }
            if day && sun.morning && w.visibility > 1000 && w.visibility <= 5000 { return "pale-misty-morning.png" }
            return day ? "dense-fog-day.png" : "dense-fog-night.png"
        case .drizzle:
            if sun.dusk { return "rainy-dusk.png" }
            if !day { return "drizzle-night.png" }
            return w.code == 55 || w.lowCloud >= 75 ? "low-clouds-drizzle-day.png" : "broken-clouds-drizzle-day.png"
        case .freezingDrizzle: return day ? "freezing-drizzle-day.png" : "freezing-drizzle-night.png"
        case .rain:
            if sun.dusk { return "rainy-dusk.png" }
            if w.code == 65 || intensity >= 1.8 { return day ? "heavy-rain-day.png" : "heavy-rain-night.png" }
            if !day { return w.code == 61 && intensity <= 0.4 ? "light-rain-night.png" : "rainy-night.png" }
            if intensity >= 1.2 { return "strong-rain-day.png" }
            if w.code == 63 || intensity >= 0.8 { return "steady-rain-day.png" }
            return "light-rain-overcast-day.png"
        case .freezingRain: return day ? "icy-rain-overcast-day.png" : "freezing-rain-night.png"
        case .rainShowers, .violentShowers:
            if sun.dusk { return "rainy-dusk.png" }
            if intensity >= 1.8 || condition == .violentShowers {
                return day ? "violent-rain-shower-day.png" : "violent-rain-shower-night.png"
            }
            return day ? "rain-shower-day.png" : "rain-shower-night.png"
        case .snow:
            if w.code == 75 || w.snowfall >= 0.8 { return day ? "heavy-snow-day.png" : "heavy-snow-night.png" }
            if !day { return "snowing-night.png" }
            return w.code == 73 || w.snowfall > 0.2 ? "bright-snowfall-day.png" : "light-snow-day.png"
        case .snowGrains: return day ? "snow-grains-day.png" : "snow-grains-night.png"
        case .snowShowers: return day ? "snow-shower-day.png" : "snow-shower-night.png"
        case .thunderstorm: return day ? "thunderstorm-day.png" : "thunderstorm-night.png"
        case .thunderstormWithHail:
            if !day { return "hail-night.png" }
            return w.code == 96 ? "hail-day.png" : "thunderstorm-with-hail-day.png"
        case .unknown, .rimeFog: preconditionFailure("Handled before visibility overrides")
        }
    }

    private static func skyScene(_ sky: Sky, _ w: Weather, _ sun: Sunlight) -> String {
        let month = w.calendar.component(.month, from: w.time)
        let spring = (3...5).contains(month), summer = (6...8).contains(month), autumn = (9...11).contains(month)
        let golden = autumn ? "maple-golden-hour.png" : "golden-afternoon.png"
        switch sky {
        case .clear, .mainlyClear:
            if !w.isDay {
                if summer && w.temperature >= 16 { return "fireflies-night.png" }
                return autumn ? "full-moon-night.png" : "clear-crescent-night.png"
            }
            if w.wind >= 35 || w.gust >= 55 { return "windy-clear-day.png" }
            if sun.morning { return spring ? "sunny-fresh-morning.png" : "sunny-morning.png" }
            if sun.golden { return golden }
            if month == 3 || month == 4 {
                let day = w.calendar.ordinality(of: .day, in: .year, for: w.time)!
                return day.isMultiple(of: 2) ? "cherry-blossom-clear-day.png" : "bright-blossom-day.png"
            }
            if spring { return "clear-green-day.png" }
            if summer && w.temperature >= 22 { return "sunny-warm-day.png" }
            return sky == .clear && w.cloud <= 15 ? "crisp-clear-day.png" : "bright-clear-day.png"
        case .partlyCloudy:
            if !w.isDay {
                return summer && w.temperature >= 16 && w.cloud <= 65 ? "fireflies-night.png" : "partly-cloudy-night.png"
            }
            if sun.golden && w.cloud <= 70 { return golden }
            if spring && w.cloud <= 55 { return "clear-green-day.png" }
            return "sunny-partly-cloudy-day.png" // sky upgrade already checked total and low cloud
        case .overcast:
            if !w.isDay { return "dark-cloudy-night.png" }
            if sun.morning && (w.visibility <= 5000 || (w.lowCloud >= 85 && w.humidity >= 92)) {
                return "pale-misty-morning.png"
            }
            return "cloudy-overcast-day.png"
        }
    }
}
