import SwiftUI
import BackgroundTasks
import WebKit
import UserNotifications

final class CampusDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    static var requestedAgenda = false
    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        BGTaskScheduler.shared.register(forTaskWithIdentifier: PlanningAlerts.taskID, using: .main) { task in
            let work = Task { @MainActor in
                PlanningAlerts.schedule()
                guard let name = UserDefaults.standard.string(forKey: "role"), let role = CampusRole(rawValue: name) else {
                    task.setTaskCompleted(success: true); return
                }
                do {
                    try await PlanningAlerts.update(role)
                    task.setTaskCompleted(success: !Task.isCancelled)
                } catch { task.setTaskCompleted(success: false) }
            }
            task.expirationHandler = { work.cancel() }
        }
        return true
    }
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .list])
    }
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler completionHandler: @escaping () -> Void) {
        Self.requestedAgenda = true
        NotificationCenter.default.post(name: .openCampusAgenda, object: nil)
        completionHandler()
    }
}
extension Notification.Name {
    static let openCampusAgenda = Notification.Name("openCampusAgenda")
}

@main
struct CampusApp: App {
    @UIApplicationDelegateAdaptor(CampusDelegate.self) var appDelegate
    var body: some Scene { WindowGroup { CampusRoot().environment(\.locale, Locale(identifier: "fr_FR")) } }
}

private enum CampusTab { case home, space, agenda, card }

struct CampusRoot: View {
    @Environment(\.scenePhase) private var phase
    @Environment(\.colorScheme) private var colorScheme
    @AppStorage("role") private var roleValue = ""
    @State private var tab = CampusTab.space
    @State private var studentReady = false
    @State private var studentPage: StudentPage?
    @State private var confirmSwitch = false
    @State private var clearing = false
    private var role: CampusRole? { CampusRole(rawValue: roleValue) }
    private var accent: Color { colorScheme == .dark ? Color(red: 1, green: 0.85, blue: 0.54) : Color(red: 0.12, green: 0.24, blue: 0.38) }

    var body: some View {
        Group {
            if let role {
                NavigationStack {
                    TabView(selection: $tab) {
                        if role == .student && studentReady {
                            StudentHome(active: tab == .home && phase == .active, open: showStudentPage,
                                        planning: { tab = .agenda }, signIn: reconnect)
                                .tabItem { Label("Accueil", systemImage: "house") }.tag(CampusTab.home)
                        }
                        if role == .trainer || (role == .student && studentReady) {
                            AgendaView(role: role) { tab = .space }.tabItem { Label("Planning", systemImage: "calendar") }.tag(CampusTab.agenda)
                        }
                        if role == .student && studentReady {
                            StudentCardView { tab = .space }.tabItem { Label("Ma carte", systemImage: "person.text.rectangle") }.tag(CampusTab.card)
                        }
                        Portal(role: role, page: studentPage, studentSession: setStudentSession)
                            .id(role)
                            .toolbar(role == .student && !studentReady ? .hidden : .automatic, for: .tabBar)
                            .tabItem { Label("Espace", systemImage: role.symbol) }.tag(CampusTab.space)
                    }
                    .navigationTitle(tab == .home ? "Intégrale Academy" : tab == .card ? "Ma carte étudiante" : tab == .agenda ? "Mon planning" : "Espace " + role.name.lowercased())
                    .navigationBarTitleDisplayMode(.inline)
                    .toolbar {
                        ToolbarItem(placement: .navigationBarTrailing) {
                            Menu {
                                Link("Assistance", destination: CampusService.url("/application"))
                                Link("Confidentialité", destination: CampusService.url("/application/confidentialite"))
                                Button("Quitter cet espace", role: .destructive) { confirmSwitch = true }
                            } label: { Image(systemName: "person.crop.circle").accessibilityLabel("Mon compte") }
                        }
                    }
                }
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 18) {
                        Image("SchoolMark").resizable().frame(width: 76, height: 76).clipShape(RoundedRectangle(cornerRadius: 16)).accessibilityHidden(true)
                        Text("Intégrale Academy").font(.largeTitle.bold()).accessibilityAddTraits(.isHeader)
                        Button { tab = .space; roleValue = CampusRole.student.rawValue } label: {
                            VStack(alignment: .leading, spacing: 16) {
                                Image(systemName: CampusRole.student.symbol).font(.largeTitle).foregroundStyle(StudentHome.gold)
                                Text("Mon espace étudiant").font(.title2.bold())
                                Text("Mon planning, mes devoirs et ma carte étudiante").font(.body)
                                    .foregroundStyle(.white.opacity(0.9))
                                Label("Accéder à mon espace", systemImage: "arrow.right.circle.fill")
                                    .font(.headline).foregroundStyle(StudentHome.gold)
                            }.multilineTextAlignment(.leading).frame(maxWidth: .infinity, alignment: .leading)
                                .padding(22).foregroundStyle(.white)
                                .background(StudentHome.navy, in: RoundedRectangle(cornerRadius: 22))
                        }.buttonStyle(.plain)
                        Text("Autres espaces").font(.headline).foregroundStyle(.secondary).padding(.top, 8)
                        ForEach([CampusRole.trainer, .company]) { choice in
                            Button { tab = .space; roleValue = choice.rawValue } label: {
                                HStack(spacing: 16) {
                                    Image(systemName: choice.symbol).frame(width: 28)
                                    Text(choice.name).font(.headline)
                                    Spacer()
                                    Image(systemName: "chevron.right").font(.footnote.weight(.semibold))
                                }.padding(20).frame(maxWidth: .infinity)
                                 .background(Color(uiColor: .secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 14))
                            }.buttonStyle(.plain)
                        }
                        Link("Besoin d’aide ?", destination: CampusService.url("/application")).padding(.top, 6)
                    }.padding(24).frame(maxWidth: 520).frame(maxWidth: .infinity)
                }.background(Color(uiColor: .systemGroupedBackground))
            }
        }
        .tint(accent)
        .disabled(clearing)
        .overlay {
            if phase != .active || clearing {
                Color(uiColor: .systemBackground).ignoresSafeArea().overlay {
                    Image("SchoolMark").resizable().frame(width: 76, height: 76).clipShape(RoundedRectangle(cornerRadius: 16))
                }.allowsHitTesting(false)
            }
        }
        .confirmationDialog("Quitter cet espace et effacer la connexion sur cet appareil ?", isPresented: $confirmSwitch, titleVisibility: .visible) {
            Button("Quitter cet espace", role: .destructive) { leave() }
            Button("Annuler", role: .cancel) {}
        }
        .onReceive(NotificationCenter.default.publisher(for: .openCampusAgenda)) { _ in openRequestedAgenda() }
        .onChange(of: phase) { value in
            if value == .active {
                openRequestedAgenda()
                if let role { Task { try? await PlanningAlerts.update(role) } }
            } else if value == .background { PlanningAlerts.schedule() }
        }
        .onAppear {
            #if CAMPUS_STORE_PREVIEWS && targetEnvironment(simulator)
            if let screen = CampusService.preview {
                roleValue = CampusRole.student.rawValue
                studentReady = true
                tab = screen == "accueil" ? .home : screen == "planning" ? .agenda : .card
            }
            #endif
            openRequestedAgenda()
        }
    }

    private func showStudentPage(_ url: URL) {
        studentPage = StudentPage(url: url)
        tab = .space
    }

    private func reconnect() {
        setStudentSession(false)
        showStudentPage(CampusService.url(CampusRole.student.home))
    }

    private func setStudentSession(_ active: Bool) {
        guard role == .student, studentReady != active else { return }
        studentPage = nil
        studentReady = active
        tab = active ? .home : .space
        if active { openRequestedAgenda() }
        if !active { PlanningAlerts.reset() }
    }

    private func openRequestedAgenda() {
        if CampusDelegate.requestedAgenda, role == .trainer || studentReady {
            CampusDelegate.requestedAgenda = false
            tab = .agenda
        }
    }

    private func leave() {
        clearing = true
        CampusDelegate.requestedAgenda = false
        tab = .space
        studentReady = false
        studentPage = nil
        roleValue = ""
        PlanningAlerts.reset()
        let store = WKWebsiteDataStore.default()
        store.removeData(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast) {
            clearing = false
        }
    }
}
