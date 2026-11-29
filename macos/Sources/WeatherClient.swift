import Foundation

enum WeatherFailure: LocalizedError {
    case offline, response(String)

    var errorDescription: String? {
        switch self {
        case .offline: return "Can't reach Open-Meteo."
        case .response(let message): return message
        }
    }
}

enum WeatherClient {
    private static let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.urlCache = nil
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.timeoutIntervalForRequest = 12
        config.timeoutIntervalForResource = 12
        return URLSession(configuration: config)
    }()

    private static func request(for location: Coordinates) -> URLRequest {
        var url = URLComponents()
        url.scheme = "https"
        url.host = "api.open-meteo.com"
        url.path = "/v1/forecast"
        url.queryItems = [
            .init(name: "latitude", value: String(location.latitude)),
            .init(name: "longitude", value: String(location.longitude)),
            .init(name: "timezone", value: "auto"), .init(name: "forecast_hours", value: "3"),
            .init(name: "past_hours", value: "3"), .init(name: "past_days", value: "1"),
            .init(name: "current", value: "temperature_2m,relative_humidity_2m,is_day,precipitation,rain,showers,snowfall,snow_depth,weather_code,cloud_cover,wind_speed_10m,wind_gusts_10m"),
            .init(name: "hourly", value: "temperature_2m,relative_humidity_2m,precipitation,rain,showers,snowfall,cloud_cover,cloud_cover_low,visibility,wind_speed_10m,wind_gusts_10m,is_day"),
            .init(name: "daily", value: "sunrise,sunset,daylight_duration")
        ]
        var request = URLRequest(url: url.url!)
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "macOS"
        request.setValue("kanagawa-cat/\(version) (+https://github.com/schmidma/kanagawa-cat)", forHTTPHeaderField: "User-Agent")
        return request
    }

    static func fetch(for location: Coordinates) async throws -> Weather {
        let request = Self.request(for: location)
        var responseFailure: Error?
        var payload: WeatherParser.Object?
        for _ in 1...3 {
            try Task.checkCancellation()
            do {
                let (data, response) = try await session.data(for: request)
                guard let http = response as? HTTPURLResponse else { throw WeatherFailure.response("Expected an HTTP response.") }
                guard (200..<300).contains(http.statusCode) else { throw WeatherFailure.response("Open-Meteo: HTTP \(http.statusCode).") }
                // JSONSerialization also auto-detects UTF-16/32, but the wire contract is UTF-8 JSON.
                guard !data.contains(0), String(data: data, encoding: .utf8) != nil else {
                    throw WeatherFailure.response("Expected UTF-8 JSON from Open-Meteo.")
                }
                guard let object = try JSONSerialization.jsonObject(with: data) as? WeatherParser.Object else {
                    throw WeatherFailure.response("Expected a JSON object from Open-Meteo.")
                }
                payload = object
                break
            } catch {
                try Task.checkCancellation()
                if error is CancellationError { throw error }
                if let urlError = error as? URLError {
                    switch urlError.code {
                    case .cancelled: throw CancellationError()
                    case .notConnectedToInternet, .cannotFindHost, .dnsLookupFailed, .cannotConnectToHost,
                         .networkConnectionLost, .timedOut, .dataNotAllowed, .internationalRoamingOff: continue
                    default: break // TLS, protocol and unexpected failures do not grant offline grace.
                    }
                }
                responseFailure = error
            }
        }
        try Task.checkCancellation()
        guard let payload else { throw responseFailure ?? WeatherFailure.offline }
        return try WeatherParser.parse(payload)
    }
}
