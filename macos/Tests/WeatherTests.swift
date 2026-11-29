import XCTest

final class WeatherTests: XCTestCase {
    private typealias Object = WeatherParser.Object

    private func fixture() throws -> Object {
        let url = try XCTUnwrap(Bundle(for: WeatherTests.self).url(forResource: "clear-day", withExtension: "json"))
        return try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? Object)
    }

    func testFixtureAndOverridePrecedence() throws {
        var w = try WeatherParser.parse(fixture())
        XCTAssertEqual(Selection.filename(for: w), "cherry-blossom-clear-day.png")
        w.sunsets = [w.time]
        w.rainRecently = true
        w.snowDepth = 0.01
        w.precipitation = 0.05
        XCTAssertEqual(Selection.filename(for: w), "snowy-dusk.png")
        w.precipitation = 0.051
        XCTAssertEqual(Selection.filename(for: w), "warm-dusk.png")
        w.precipitation = 0
        w.visibility = 1000
        XCTAssertEqual(Selection.filename(for: w), "foggy-dusk.png")
        w.code = 48
        XCTAssertEqual(Selection.filename(for: w), "rime-freezing-fog-day.png")
        w.code = 404
        XCTAssertEqual(Selection.filename(for: w), Selection.indeterminate)
        w.code = 61 // WMO rain even with no measurable precipitation.
        XCTAssertEqual(Selection.filename(for: w), "rainy-dusk.png")
        w.sunsets = []
        w.showers = 1.2
        XCTAssertEqual(Selection.filename(for: w), "strong-rain-day.png")
    }

    func testCloudMeasurementsOnlyUpgradeReportedSky() throws {
        var w = try WeatherParser.parse(fixture())
        let cases: [(code: Int, cloud: Double, lowCloud: Double, day: String, night: String)] = [
            (0, 0, 70, "cherry-blossom-clear-day.png", "clear-crescent-night.png"),
            (0, 0, 71, "cloudy-overcast-day.png", "dark-cloudy-night.png"),
            (0, 91, 0, "cloudy-overcast-day.png", "dark-cloudy-night.png"),
            (2, 0, 0, "clear-green-day.png", "partly-cloudy-night.png"),
            (3, 0, 0, "cloudy-overcast-day.png", "dark-cloudy-night.png")
        ]
        for item in cases {
            w.code = item.code
            w.cloud = item.cloud
            w.lowCloud = item.lowCloud
            w.isDay = true
            XCTAssertEqual(Selection.filename(for: w), item.day)
            w.isDay = false
            XCTAssertEqual(Selection.filename(for: w), item.night)
        }
        w.code = 61 // Cloud upgrades must not erase precipitation codes.
        XCTAssertEqual(Selection.filename(for: w), "light-rain-night.png")
    }

    func testNearestHourAndRainWindow() throws {
        var data = try fixture()
        var hourly: Object = ["time": ["2026-04-10T09:30", "2026-04-10T12:00", "2026-04-10T13:00"],
                              "visibility": [NSNull(), 5000, 1000], "cloud_cover_low": [NSNull(), "5", 25],
                              "rain": [0.1, 0.06, NSNull()], "showers": [0, 0, NSNull()]]
        data["hourly"] = hourly
        let w = try WeatherParser.parse(data)
        XCTAssertEqual(w.visibility, 5000) // First of two equally close hours.
        XCTAssertFalse(w.rainRecently) // Per-row threshold, not a sum across the window.
        hourly["showers"] = [0.01, 0, NSNull()]
        data["hourly"] = hourly
        XCTAssertTrue(try WeatherParser.parse(data).rainRecently) // Inclusive start, rain plus showers.
        hourly["rain"] = [0.1, NSNull(), NSNull()]
        data["hourly"] = hourly
        XCTAssertThrowsError(try WeatherParser.parse(data)) // Validate all rows even after a hit.
    }

    func testSolarEventsAcrossMidnightAndPolarSentinels() throws {
        var data = try fixture()
        var current = try XCTUnwrap(data["current"] as? Object)
        current["time"] = "2026-04-10T00:45"
        current["is_day"] = "false"
        data["current"] = current
        data["hourly"] = ["time": ["2026-04-09T21:45", "2026-04-10T02:15"], "rain": [0], "showers": [0],
                          "cloud_cover_low": [NSNull(), 5], "visibility": [NSNull(), 20000]] as Object
        var daily: Object = ["time": ["2026-04-09", "2026-04-10"], "daylight_duration": [84000, 86400],
                             "sunrise": [NSNull(), NSNull()], "sunset": ["2026-04-09T23:45", "2026-04-10T00:45"]]
        data["daily"] = daily
        var w = try WeatherParser.parse(data)
        XCTAssertEqual(Selection.filename(for: w), "clear-crescent-night.png") // Upper dusk bound is exclusive.
        w.time.addTimeInterval(-60)
        XCTAssertEqual(Selection.filename(for: w), "warm-dusk.png") // Previous day's event still applies.
        daily["sunset"] = ["2026-04-10T00:30", NSNull()] // Next-date event is valid for the previous row.
        data["daily"] = daily
        XCTAssertEqual(try Selection.filename(for: WeatherParser.parse(data)), "warm-dusk.png")
        daily["daylight_duration"] = [0, 86400]
        data["daily"] = daily
        current["is_day"] = true
        data["current"] = current
        XCTAssertEqual(try Selection.filename(for: WeatherParser.parse(data)), "cherry-blossom-clear-day.png")
    }

    func testRejectsNoncanonicalDatesOffsetsAndBooleanMeasurements() throws {
        let original = try fixture()
        for invalid in ["7200", true, 7200.0, 50401] as [Any] {
            var data = original
            data["utc_offset_seconds"] = invalid
            XCTAssertThrowsError(try WeatherParser.parse(data))
        }
        for invalid in ["2026-04-9T12:30", "2026-04-31T12:30", "2026-04-10T24:30"] {
            var data = original, hourly = try XCTUnwrap(original["hourly"] as? Object)
            hourly["time"] = ["2026-04-10T09:00", "2026-04-10T12:00", invalid]
            data["hourly"] = hourly
            XCTAssertThrowsError(try WeatherParser.parse(data)) { error in
                XCTAssertEqual((error as? InvalidWeather)?.field, "hourly.time[2]")
            }
        }
        var data = original, current = try XCTUnwrap(original["current"] as? Object)
        current["wind_speed_10m"] = true
        data["current"] = current
        XCTAssertThrowsError(try WeatherParser.parse(data))
    }

    func testGraceIsBoundToLocationAndPastHour() throws {
        XCTAssertNil(Coordinates(latitude: "", longitude: "0"))
        XCTAssertNil(Coordinates(latitude: "nan", longitude: "0"))
        let here = try XCTUnwrap(Coordinates(latitude: "0", longitude: "0"))
        let there = try XCTUnwrap(Coordinates(latitude: "1", longitude: "0"))
        let success = LastSuccess(location: here, date: Date(timeIntervalSince1970: 0))
        XCTAssertFalse(success.grantsGrace(at: success.date.addingTimeInterval(-1), for: here))
        XCTAssertFalse(success.grantsGrace(at: success.date, for: there))
        XCTAssertTrue(success.grantsGrace(at: success.date.addingTimeInterval(3599), for: here))
        XCTAssertFalse(success.grantsGrace(at: success.date.addingTimeInterval(3600), for: here))
    }
}
