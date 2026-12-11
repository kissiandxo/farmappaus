import Foundation

/// A believable, slowly changing restaurant for demo mode (sales demos and App Review,
/// which can't reach a box on a customer's local network).
enum DemoData {
    static func status(at date: Date) -> SiteStatus {
        let t = date.timeIntervalSince1970
        let wave = (sin(t / 90) + 1) / 2            // 0...1 over a few minutes
        let waiting = 2 + Int((wave * 6).rounded())
        let longest = 240 + wave * 540                // 4 to 13 minutes

        let seats = [4, 2, 2, 4, 6, 4, 2, 8]
        var tables: [String: Table] = [:]
        for (i, s) in seats.enumerated() {
            let phase = sin(t / 120 + Double(i) * 1.7)
            let occupied = phase > -0.35
            let since = (t / 7 + Double(i) * 431).truncatingRemainder(dividingBy: 3600)
            tables["Table \(i + 1)"] = Table(occupied: occupied,
                                             people: occupied ? max(1, s - i % 2) : 0,
                                             seats: s,
                                             stateForS: since)
        }
        let occupiedCount = tables.values.filter(\.occupied).count
        let diners = tables.values.reduce(0) { $0 + $1.people }

        let front = Camera(
            camera: "front_door", lastFrameTs: t, peopleInView: waiting + 1,
            areas: ["entry_area": waiting + 1],
            queues: ["host_stand": Queue(length: waiting, longestWaitS: longest)],
            tables: [:],
            door: Door(entered: 214 + Int(t / 60) % 40, exited: 188 + Int(t / 60) % 35),
            last15min: Recent(waitsCompleted: 11, avgWaitS: 380 + wave * 120, maxWaitS: 720,
                              walkouts: wave > 0.8 ? 3 : 1, tableTurns: 0, avgTableTurnS: nil))
        let dining = Camera(
            camera: "dining_room", lastFrameTs: t, peopleInView: diners,
            areas: ["dining_floor": diners], queues: [:], tables: tables,
            door: Door(entered: 0, exited: 0),
            last15min: Recent(waitsCompleted: 0, avgWaitS: nil, maxWaitS: nil, walkouts: 0,
                              tableTurns: 4, avgTableTurnS: 3120))

        var alerts = [AlertItem(rule: "queue_length", key: "host_stand", severity: "warning",
                                message: "9 people waiting at host_stand", value: 9, threshold: 8,
                                ts: (t / 3600).rounded(.down) * 3600)]
        if longest > 600 {
            alerts.append(AlertItem(rule: "long_wait", key: "host_stand", severity: "warning",
                                    message: "Someone at host_stand has waited \(Int(longest / 60)) min",
                                    value: longest, threshold: 600, ts: (t / 300).rounded(.down) * 300))
        }

        return SiteStatus(
            site: "Demo Bistro", ts: t,
            summary: Summary(peopleWaiting: waiting, longestWaitS: longest,
                             occupancy: waiting + 1 + diners,
                             tablesOccupied: occupiedCount, tablesTotal: seats.count),
            cameras: [front, dining], alerts: alerts)
    }
}
