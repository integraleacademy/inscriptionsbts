import SwiftUI

/// The signed-in home uses the same WebKit session as the school portal.
/// No names, meeting links, grades or tasks are persisted on the device.
struct StudentHome: View {
    static let navy = Color(red: 0.10, green: 0.19, blue: 0.30)
    static let gold = Color(red: 1, green: 0.85, blue: 0.54)
    let active: Bool
    let open: (URL) -> Void
    let planning: () -> Void
    let signIn: () -> Void
    @State private var summary: StudentOverview?
    @State private var errorText: String?
    @State private var requestID = UUID()

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                if active, let summary {
                    header(summary)
                    lessonCard(summary.nextLesson)
                    shortcuts
                    actions(summary.tasks)
                } else if let errorText {
                    VStack(spacing: 18) {
                        Image(systemName: "arrow.triangle.2.circlepath").font(.largeTitle)
                        Text(errorText).multilineTextAlignment(.center)
                        Button("Réessayer") { Task { await reload() } }.buttonStyle(.borderedProminent)
                        Button("Ouvrir mon espace") { open(CampusService.url(CampusRole.student.home)) }
                    }.frame(maxWidth: .infinity).padding(.top, 60)
                } else {
                    ProgressView("Chargement de ton espace…").frame(maxWidth: .infinity).padding(.top, 60)
                }
            }.padding(18).frame(maxWidth: 700).frame(maxWidth: .infinity)
        }
        .background(Color(uiColor: .systemGroupedBackground))
        .refreshable { await reload() }
        .task(id: active) {
            guard active else { clear(); return }
            await reload()
            // Update the current class while the home is actually on screen.
            while !Task.isCancelled && summary != nil {
                do { try await Task.sleep(nanoseconds: 60_000_000_000) } catch { return }
                await reload()
            }
        }
        .onDisappear { clear() }
    }

    private func header(_ value: StudentOverview) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .center, spacing: 12) {
                Text(value.firstName.isEmpty ? "Bonjour !" : "Bonjour \(value.firstName) !")
                    .font(.largeTitle.bold()).accessibilityAddTraits(.isHeader)
                Spacer(minLength: 0)
                Button {
                    if let page = URL(string: "/espace/mon-dossier#notifications", relativeTo: CampusService.origin) {
                        open(page.absoluteURL)
                    }
                } label: {
                    Image(systemName: "bell").font(.title2).frame(width: 44, height: 44)
                        .background(Color(uiColor: .secondarySystemGroupedBackground), in: Circle())
                        .overlay(alignment: .topTrailing) {
                            if value.unread > 0 {
                                Text("\(value.unread)").font(.caption2.bold()).padding(4)
                                    .foregroundStyle(Self.navy).background(Self.gold, in: Circle())
                            }
                        }
                }.accessibilityLabel("Mon espace, \(value.unread) notifications non lues")
            }
            Text([value.program, value.day].filter { !$0.isEmpty }.joined(separator: " · "))
                .foregroundStyle(.secondary).font(.subheadline)
            if !value.status.isEmpty { Text(value.status).font(.subheadline.weight(.semibold)) }
        }
    }

    private func lessonCard(_ course: StudentOverview.Lesson?) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Label(course?.live == true ? "En ce moment" : "Prochain cours", systemImage: "clock")
                .font(.subheadline.bold()).foregroundStyle(Self.gold)
            if let course {
                Text(course.subject).font(.title2.bold()).accessibilityAddTraits(.isHeader)
                if !course.title.isEmpty && course.title != course.subject {
                    Text(course.title).font(.body)
                }
                VStack(alignment: .leading, spacing: 6) {
                    Text(course.day)
                    Text("\(course.start) – \(course.end)").font(.title3.bold().monospacedDigit())
                    if !course.trainer.isEmpty { Label(course.trainer, systemImage: "person") }
                    if !course.room.isEmpty { Label(course.room, systemImage: "mappin.and.ellipse") }
                }.font(.subheadline)
                if let url = course.meeting {
                    Link(destination: url) {
                        Label("Rejoindre sur Zoom", systemImage: "video.fill").font(.headline)
                            .frame(maxWidth: .infinity, minHeight: 46).padding(.horizontal, 4)
                            .background(Self.gold, in: RoundedRectangle(cornerRadius: 12))
                            .foregroundStyle(Self.navy)
                    }
                }
            } else {
                Text("Aucun autre cours programmé pour le moment.").font(.headline)
            }
            Button(action: planning) {
                HStack {
                    Text("Voir mon planning")
                    Spacer()
                    Image(systemName: "arrow.right")
                }.font(.subheadline.bold()).frame(minHeight: 44).contentShape(Rectangle())
            }.buttonStyle(.plain)
        }
        .frame(maxWidth: .infinity, alignment: .leading).padding(20)
        .foregroundStyle(.white).background(Self.navy, in: RoundedRectangle(cornerRadius: 22))
    }

    private var shortcuts: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 135), spacing: 12)], spacing: 12) {
            shortcut("Devoirs et notes", "checklist", "devoirs-notes")
            shortcut("Mes cours", "books.vertical", "pedagogie")
            shortcut("Documents", "folder", "documents")
            shortcut("Absences", "clock.badge.exclamationmark", "absences")
        }
    }

    private func shortcut(_ label: String, _ symbol: String, _ path: String) -> some View {
        Button { open(CampusService.url("/espace/" + path)) } label: {
            VStack(alignment: .leading, spacing: 12) {
                Image(systemName: symbol).font(.title2)
                Text(label).font(.subheadline.bold()).multilineTextAlignment(.leading)
            }
            .padding(14).frame(maxWidth: .infinity, minHeight: 98, alignment: .topLeading)
            .background(Color(uiColor: .secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 16))
        }.buttonStyle(.plain)
    }

    @ViewBuilder private func actions(_ items: [StudentOverview.Action]) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("À faire").font(.title2.bold()).accessibilityAddTraits(.isHeader)
            if items.isEmpty {
                Text("Tu es à jour.").foregroundStyle(.secondary)
            } else {
                ForEach(items) { item in
                    Button { open(item.destination) } label: {
                        HStack(spacing: 12) {
                            Image(systemName: item.absence ? "doc.viewfinder" : "pencil")
                            VStack(alignment: .leading, spacing: 4) {
                                Text(item.title).font(.headline)
                                Text(item.detail).font(.subheadline).foregroundStyle(.secondary)
                            }.multilineTextAlignment(.leading)
                            Spacer()
                            Image(systemName: "chevron.right").font(.footnote)
                        }.padding(16).background(Color(uiColor: .secondarySystemGroupedBackground),
                                                 in: RoundedRectangle(cornerRadius: 14))
                    }.buttonStyle(.plain)
                }
            }
        }
    }

    private func clear() {
        requestID = UUID()
        summary = nil
        errorText = nil
    }

    @MainActor private func reload() async {
        guard active && !Task.isCancelled else { return }
        let id = UUID()
        requestID = id
        errorText = nil
        do {
            let value = try await CampusService.studentHome()
            guard requestID == id, !Task.isCancelled else { return }
            summary = value
        } catch {
            guard requestID == id, !Task.isCancelled else { return }
            summary = nil
            if case CampusIssue.signIn = error { signIn(); return }
            errorText = "Impossible d’afficher ton accueil pour le moment."
        }
    }
}
