import Foundation

// Mirrors GET /api/status from hostline/api.py. Explicit CodingKeys on purpose:
// a snake_case key strategy would also rewrite zone names used as dictionary keys.

struct SiteStatus: Decodable, Equatable {
    let site: String
    let ts: Double
    let summary: Summary
    let cameras: [Camera]
    let alerts: [AlertItem]
}

struct Summary: Decodable, Equatable {
    let peopleWaiting: Int
    let longestWaitS: Double
    let occupancy: Int
    let tablesOccupied: Int
    let tablesTotal: Int

    enum CodingKeys: String, CodingKey {
        case peopleWaiting = "people_waiting", longestWaitS = "longest_wait_s", occupancy
        case tablesOccupied = "tables_occupied", tablesTotal = "tables_total"
    }
}

struct Camera: Decodable, Equatable {
    let camera: String
    let lastFrameTs: Double?
    let peopleInView: Int
    let areas: [String: Int]
    let queues: [String: Queue]
    let tables: [String: Table]
    let door: Door
    let last15min: Recent

    enum CodingKeys: String, CodingKey {
        case camera, areas, queues, tables, door
        case lastFrameTs = "last_frame_ts", peopleInView = "people_in_view", last15min = "last_15min"
    }
}

struct Queue: Decodable, Equatable {
    let length: Int
    let longestWaitS: Double
    enum CodingKeys: String, CodingKey { case length, longestWaitS = "longest_wait_s" }
}

struct Table: Decodable, Equatable {
    let occupied: Bool
    let people: Int
    let seats: Int
    let stateForS: Double?
    enum CodingKeys: String, CodingKey { case occupied, people, seats, stateForS = "state_for_s" }
}

struct Door: Decodable, Equatable {
    let entered: Int
    let exited: Int
    enum CodingKeys: String, CodingKey { case entered = "in", exited = "out" }
}

struct Recent: Decodable, Equatable {
    let waitsCompleted: Int
    let avgWaitS: Double?
    let maxWaitS: Double?
    let walkouts: Int
    let tableTurns: Int
    let avgTableTurnS: Double?
    enum CodingKeys: String, CodingKey {
        case walkouts
        case waitsCompleted = "waits_completed", avgWaitS = "avg_wait_s", maxWaitS = "max_wait_s"
        case tableTurns = "table_turns", avgTableTurnS = "avg_table_turn_s"
    }
}

struct AlertItem: Decodable, Equatable, Identifiable {
    let rule: String
    let key: String
    let severity: String
    let message: String
    let value: Double
    let threshold: Double
    let ts: Double
    var id: String { "\(rule)|\(key)|\(ts)" }
    var isCritical: Bool { severity == "critical" }
}

struct TableRow: Identifiable {
    let name: String
    let table: Table
    var id: String { name }
}

extension SiteStatus {
    var tableRows: [TableRow] {
        cameras.flatMap { $0.tables.map { TableRow(name: $0.key, table: $0.value) } }
            .sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }

    /// Average completed wait over the last 15 minutes, weighted across cameras.
    var avgWait15m: Double? {
        let done = cameras.reduce(0) { $0 + $1.last15min.waitsCompleted }
        guard done > 0 else { return nil }
        let total = cameras.reduce(0.0) { $0 + ($1.last15min.avgWaitS ?? 0) * Double($1.last15min.waitsCompleted) }
        return total / Double(done)
    }

    var walkouts15m: Int { cameras.reduce(0) { $0 + $1.last15min.walkouts } }
}

func formatDuration(_ seconds: Double?) -> String {
    guard let s = seconds, s.isFinite, s >= 0 else { return "–" }
    let total = Int(s.rounded())
    return String(format: "%d:%02d", total / 60, total % 60)
}
