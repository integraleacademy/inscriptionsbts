import SwiftUI
import BackgroundTasks
import CryptoKit
import UserNotifications

@MainActor
enum PlanningAlerts {
    static let taskID = "com.integraleacademy.campus.refresh"
    static let defaults = UserDefaults.standard
    static var revision = UUID()

    static func reset() {
        revision = UUID()
        for key in ["planningAlerts", "planningOwner", "planningDays"] { defaults.removeObject(forKey: key) }
        BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: taskID)
        UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: ["planning-change"])
        UNUserNotificationCenter.current().removePendingNotificationRequests(withIdentifiers: ["planning-change"])
    }

    static func schedule() {
        guard defaults.bool(forKey: "planningAlerts") else { return }
        let request = BGAppRefreshTaskRequest(identifier: taskID)
        request.earliestBeginDate = Date(timeIntervalSinceNow: 30 * 60)
        try? BGTaskScheduler.shared.submit(request)
    }

    static func update(_ role: CampusRole) async throws {
        guard role != .company, defaults.bool(forKey: "planningAlerts") else { return }
        let token = revision
        let week = try await CampusService.week(role)
        let next = CampusService.parisCalendar.date(byAdding: .day, value: 7, to: Date())!
        let second = try await CampusService.week(role, date: CampusService.dateKey(next))
        guard token == revision, week.owner == second.owner, defaults.bool(forKey: "planningAlerts"),
              defaults.string(forKey: "role") == role.rawValue else { return }
        let previous = defaults.string(forKey: "planningOwner") == week.owner
            ? (defaults.dictionary(forKey: "planningDays") as? [String: String] ?? [:]) : [:]
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        var latest: [String: String] = [:]
        for day in week.days + second.days where day.date >= week.today {
            var bytes = Data(day.status.utf8)
            bytes.append(try encoder.encode(day.courses.sorted { $0.id < $1.id }))
            latest[day.date] = SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
        }
        let changed = latest.contains { date, hash in previous[date].map { $0 != hash } ?? false }
        defaults.set(week.owner, forKey: "planningOwner")
        defaults.set(latest, forKey: "planningDays")
        if changed {
            let content = UNMutableNotificationContent()
            content.title = "Intégrale Academy"
            content.body = "Votre planning a changé. Ouvrez l’app pour le consulter."
            content.sound = .default
            try await UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "planning-change", content: content, trigger: nil))
        }
    }
}

struct AgendaView: View {
    let role: CampusRole
    let openSpace: () -> Void
    @State private var date = Date()
    @State private var week: CampusWeek?
    @State private var message: String?
    @State private var retry = 0
    @AppStorage("planningAlerts") private var alerts = false
    @State private var permissionMessage: String?
    @State private var enabling = false

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Button { move(-7) } label: { Image(systemName: "chevron.left") }.accessibilityLabel("Semaine précédente")
                Spacer()
                Button("Cette semaine") { date = Date(); retry += 1 }
                Spacer()
                Button { move(7) } label: { Image(systemName: "chevron.right") }.accessibilityLabel("Semaine suivante")
            }.padding()
            if let week {
                List {
                    Section {
                        ForEach(week.days) { day in
                            VStack(alignment: .leading, spacing: 7) {
                                Text(day.label.capitalized).font(.headline)
                                if day.courses.isEmpty { Text(day.status).foregroundStyle(.secondary) }
                                ForEach(day.courses) { course in
                                    VStack(alignment: .leading, spacing: 3) {
                                        Text("\(course.start) – \(course.end)").font(.subheadline.monospacedDigit().weight(.semibold))
                                        Text(course.subject).font(.body.weight(.medium))
                                        if !course.title.isEmpty && course.title != course.subject { Text(course.title) }
                                        Text([course.room, course.trainer].filter { !$0.isEmpty }.joined(separator: " · ")).font(.footnote).foregroundStyle(.secondary)
                                    }.padding(.vertical, 3)
                                }
                            }.padding(.vertical, 3)
                        }
                    } header: { Text(week.label) }
                    if !week.message.isEmpty { Text(week.message).foregroundStyle(.secondary) }
                    Section {
                        Toggle("Alertes de changement", isOn: Binding(get: { alerts }, set: setAlerts)).disabled(enabling)
                        if let permissionMessage { Text(permissionMessage).font(.footnote) }
                    } footer: { Text("Compare cette semaine et la suivante lorsque l’iPhone ou l’iPad actualise le planning.") }
                }.refreshable { await load(); try? await PlanningAlerts.update(role) }
            } else if let message {
                Spacer()
                Text(message).multilineTextAlignment(.center).padding()
                Button("Ouvrir mon espace", action: openSpace)
                Button("Réessayer") { retry += 1 }.padding()
                Spacer()
            } else { Spacer(); ProgressView("Chargement du planning…"); Spacer() }
        }
        .task(id: "\(CampusService.dateKey(date))-\(retry)") { await load() }
    }

    private func move(_ days: Int) { date = CampusService.parisCalendar.date(byAdding: .day, value: days, to: date) ?? date }

    @MainActor private func load() async {
        let key = CampusService.dateKey(date)
        week = nil; message = nil
        do {
            let result = try await CampusService.week(role, date: key)
            if !Task.isCancelled && key == CampusService.dateKey(date) { week = result }
        } catch { if !Task.isCancelled { message = error.localizedDescription } }
    }

    private func setAlerts(_ enable: Bool) {
        if !enable { PlanningAlerts.reset(); alerts = false; permissionMessage = nil; return }
        enabling = true
        let revision = PlanningAlerts.revision
        Task { @MainActor in
            defer { enabling = false }
            do {
                let allowed = try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
                guard revision == PlanningAlerts.revision else { return }
                alerts = allowed
                if allowed {
                    permissionMessage = nil
                    try await PlanningAlerts.update(role)
                    PlanningAlerts.schedule()
                } else { permissionMessage = "Vous pouvez autoriser les notifications dans Réglages." }
            } catch { permissionMessage = error.localizedDescription }
        }
    }
}
