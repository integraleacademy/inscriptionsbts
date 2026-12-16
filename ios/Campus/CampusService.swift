import Foundation
import WebKit

enum CampusRole: String, CaseIterable, Identifiable {
    case student, trainer, company
    var id: String { rawValue }
    var name: String {
        switch self { case .student: return "Étudiant"; case .trainer: return "Formateur"; case .company: return "Entreprise" }
    }
    var symbol: String {
        switch self { case .student: return "graduationcap"; case .trainer: return "person.2"; case .company: return "building.2" }
    }
    var home: String {
        switch self { case .student: return "/espace/mon-dossier"; case .trainer: return "/formateur"; case .company: return "/entreprise" }
    }
}

enum CampusIssue: LocalizedError {
    case signIn, unavailable, invalid, wallet
    var errorDescription: String? {
        switch self {
        case .signIn: return "Connectez-vous dans l’onglet Espace pour continuer."
        case .unavailable: return "Ce document est indisponible pour le moment. Votre espace indique son état."
        case .invalid: return "Les informations n’ont pas pu être chargées. Vérifiez la connexion et réessayez."
        case .wallet: return "L’ajout à Cartes est indisponible sur cet appareil."
        }
    }
}

struct StudentOverview: Decodable {
    let firstName, program, day, status: String
    let nextLesson: Lesson?
    let tasks: [Action]
    let unread: Int

    struct Lesson: Decodable {
        let subject, title, day, start, end, room, trainer, zoom: String
        let live: Bool
        var meeting: URL? {
            guard let url = URL(string: zoom), url.scheme == "https",
                  url.port == nil || url.port == 443, url.user == nil, url.password == nil,
                  let host = url.host?.lowercased(),
                  ["zoom.us", "zoom.com", "zoomgov.com"].contains(where: { host == $0 || host.hasSuffix("." + $0) })
            else { return nil }
            return url
        }
    }

    struct Action: Decodable, Identifiable {
        let title, detail, href: String
        var id: String { href }
        var absence: Bool { href.hasPrefix("/espace/absences/") }
        var destination: URL {
            // Only the two action types issued by the student workspace may be opened.
            if href.range(of: #"^/espace/(absences/|devoirs-notes#travail-)[A-Za-z0-9_-]+$"#,
                          options: .regularExpression) != nil,
               let url = URL(string: href, relativeTo: CampusService.origin)?.absoluteURL,
               CampusService.trusted(url) { return url }
            return CampusService.url(absence ? "/espace/absences" : "/espace/devoirs-notes")
        }
    }
}

struct CampusWeek: Decodable {
    let owner, start, today, label, message: String
    let days: [Day]
    struct Day: Decodable, Identifiable {
        let date, label, status: String
        let courses: [Course]
        var id: String { date }
    }
    struct Course: Codable, Identifiable {
        let id, start, end, subject, title, room, trainer: String
    }
}

private final class NoRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

enum CampusService {
    #if CAMPUS_STORE_PREVIEWS && targetEnvironment(simulator)
    // The screenshot build reads only synthetic files installed in its simulator sandbox.
    static var preview: String? { ProcessInfo.processInfo.environment["CAMPUS_STORE_SCREEN"] }

    private static func previewFile(for url: URL) throws -> Data {
        let name: String
        switch url.path {
        case "/application/ios/student/accueil": name = "accueil.json"
        case "/application/ios/student/semaine": name = "semaine.json"
        case "/espace/documents/carte-etudiante/recto.png": name = "recto.png"
        case "/espace/documents/carte-etudiante/verso.png": name = "verso.png"
        default: throw CampusIssue.unavailable
        }
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("CampusPreviews")
        return try Data(contentsOf: folder.appendingPathComponent(name))
    }
    #endif

    static let origin = URL(string: "https://inscriptionsbts.onrender.com")!
    private static let transport: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.httpShouldSetCookies = false
        config.httpCookieStorage = nil
        config.urlCache = nil
        config.timeoutIntervalForRequest = 25
        return URLSession(configuration: config, delegate: NoRedirect(), delegateQueue: nil)
    }()

    static func trusted(_ url: URL) -> Bool {
        url.scheme?.lowercased() == "https" && url.host?.lowercased() == origin.host &&
            (url.port == nil || url.port == 443) && url.user == nil && url.password == nil
    }

    static func url(_ path: String) -> URL { origin.appendingPathComponent(String(path.drop(while: { $0 == "/" }))) }

    @MainActor static func data(at url: URL, type: String) async throws -> Data {
        let resource = try await download(at: url, type: type)
        return resource.data
    }

    @MainActor static func download(at url: URL, type: String) async throws -> (data: Data, specimen: Bool) {
        guard trusted(url) else { throw CampusIssue.invalid }
        #if CAMPUS_STORE_PREVIEWS && targetEnvironment(simulator)
        if preview != nil { return (try previewFile(for: url), true) }
        #endif
        let cookies = await WKWebsiteDataStore.default().httpCookieStore.allCookies()
        let matching = cookies.filter { cookie in
            let domain = cookie.domain.lowercased()
            let host = url.host!.lowercased()
            let hostMatches = domain.hasPrefix(".") ? (host == String(domain.dropFirst()) || host.hasSuffix(domain)) : host == domain
            let pathMatches = url.path == cookie.path ||
                url.path.hasPrefix(cookie.path.hasSuffix("/") ? cookie.path : cookie.path + "/")
            return hostMatches && pathMatches && (cookie.expiresDate.map { $0 > Date() } ?? true)
        }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData)
        for (name, value) in HTTPCookie.requestHeaderFields(with: matching) { request.setValue(value, forHTTPHeaderField: name) }
        let (bytes, result) = try await transport.data(for: request)
        guard let response = result as? HTTPURLResponse else { throw CampusIssue.invalid }
        if response.statusCode == 401 || (300..<400).contains(response.statusCode) { throw CampusIssue.signIn }
        guard response.statusCode == 200, response.mimeType == type else { throw CampusIssue.unavailable }
        return (bytes, response.value(forHTTPHeaderField: "X-Campus-Specimen") == "1")
    }

    @MainActor static func week(_ role: CampusRole, date: String? = nil) async throws -> CampusWeek {
        var address = URLComponents(url: url("/application/ios/\(role.rawValue)/semaine"), resolvingAgainstBaseURL: false)!
        if let date { address.queryItems = [URLQueryItem(name: "date", value: date)] }
        return try await JSONDecoder().decode(CampusWeek.self, from: data(at: address.url!, type: "application/json"))
    }

    @MainActor static func studentHome() async throws -> StudentOverview {
        let bytes = try await data(at: url("/application/ios/student/accueil"), type: "application/json")
        return try JSONDecoder().decode(StudentOverview.self, from: bytes)
    }

    static var parisCalendar: Calendar {
        var cal = Calendar(identifier: .iso8601)
        cal.timeZone = TimeZone(identifier: "Europe/Paris")!
        return cal
    }
    static func dateKey(_ date: Date) -> String {
        let parts = parisCalendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", parts.year!, parts.month!, parts.day!)
    }
}
