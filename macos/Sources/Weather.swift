import Foundation

enum Sky: Int {
    case clear, mainlyClear, partlyCloudy, overcast
}

enum Condition: Equatable {
    case sky(Sky), fog, rimeFog, drizzle, freezingDrizzle, rain, freezingRain, snow, snowGrains
    case rainShowers, violentShowers, snowShowers, thunderstorm, thunderstormWithHail, unknown

    init(code: Int) {
        switch code {
        case 0...3: self = .sky(Sky(rawValue: code)!)
        case 45: self = .fog
        case 48: self = .rimeFog
        case 51, 53, 55: self = .drizzle
        case 56, 57: self = .freezingDrizzle
        case 61, 63, 65: self = .rain
        case 66, 67: self = .freezingRain
        case 71, 73, 75: self = .snow
        case 77: self = .snowGrains
        case 80, 81: self = .rainShowers
        case 82: self = .violentShowers
        case 85, 86: self = .snowShowers
        case 95: self = .thunderstorm
        case 96, 99: self = .thunderstormWithHail
        default: self = .unknown
        }
    }

    var description: String {
        switch self {
        case .sky(.clear): return "Clear"
        case .sky(.mainlyClear): return "Mainly clear"
        case .sky(.partlyCloudy): return "Partly cloudy"
        case .sky(.overcast): return "Overcast"
        case .fog: return "Fog"
        case .rimeFog: return "Freezing fog"
        case .drizzle: return "Drizzle"
        case .freezingDrizzle: return "Freezing drizzle"
        case .rain: return "Rain"
        case .freezingRain: return "Freezing rain"
        case .snow: return "Snow"
        case .snowGrains: return "Snow grains"
        case .rainShowers: return "Rain showers"
        case .violentShowers: return "Violent rain showers"
        case .snowShowers: return "Snow showers"
        case .thunderstorm: return "Thunderstorm"
        case .thunderstormWithHail: return "Thunderstorm with hail"
        case .unknown: return "Unknown weather"
        }
    }
}

struct Weather {
    var time: Date
    var calendar: Calendar // Gregorian, using the API's fixed UTC offset, not the Mac's time zone.
    var code: Int
    var isDay: Bool
    var sunrises: [Date]
    var sunsets: [Date]
    var temperature, cloud, lowCloud, visibility, humidity, wind, gust: Double
    var precipitation, rain, showers, snowfall, snowDepth: Double
    var rainRecently: Bool

    var condition: Condition { Condition(code: code) }

    var isDry: Bool {
        switch condition {
        case .sky, .fog, .rimeFog, .unknown:
            return precipitation <= 0.05 && rain <= 0.05 && showers <= 0.05 && snowfall <= 0
        default: return false // A precipitation WMO code wins even when measurements are zero.
        }
    }
}
