import SwiftUI
import WebKit
import VisionKit
import PassKit

struct StudentPage: Identifiable {
    let id = UUID()
    let url: URL
}

struct Portal: UIViewControllerRepresentable {
    let role: CampusRole
    let page: StudentPage?
    let studentSession: (Bool) -> Void
    func makeUIViewController(context: Context) -> PortalController {
        PortalController(role: role, studentSession: studentSession)
    }
    func updateUIViewController(_ controller: PortalController, context: Context) {
        if let page { controller.open(page) }
    }
}

final class PortalController: UIViewController, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate,
                              VNDocumentCameraViewControllerDelegate, PKAddPassesViewControllerDelegate {
    private let role: CampusRole
    private let studentSession: (Bool) -> Void
    private var openedPage: UUID?
    private let web: WKWebView = {
        let config = WKWebViewConfiguration()
        config.applicationNameForUserAgent = "IntegraleCampus/1.0"
        return WKWebView(frame: .zero, configuration: config)
    }()
    private let bar = UIToolbar()
    private lazy var back = UIBarButtonItem(image: UIImage(systemName: "chevron.backward"),
                                            style: .plain, target: self, action: #selector(goBack))
    private lazy var scan = UIBarButtonItem(title: "Scanner un justificatif", style: .plain,
                                            target: self, action: #selector(startScan))
    private var scanPage: URL?
    private var destinations: [ObjectIdentifier: URL] = [:]
    private var activeWallet = false
    private var initialRequest: URLRequest { URLRequest(url: CampusService.url(role.home)) }

    init(role: CampusRole, studentSession: @escaping (Bool) -> Void) {
        self.role = role
        self.studentSession = studentSession
        super.init(nibName: nil, bundle: nil)
    }
    required init?(coder: NSCoder) { return nil }

    func open(_ page: StudentPage) {
        guard role == .student, page.id != openedPage,
              CampusService.trusted(page.url), page.url.path.hasPrefix("/espace/") else { return }
        openedPage = page.id
        loadViewIfNeeded()
        web.load(URLRequest(url: page.url, cachePolicy: .reloadIgnoringLocalCacheData))
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true
        web.scrollView.keyboardDismissMode = .interactive
        back.accessibilityLabel = "Page précédente"
        let stack = UIStackView(arrangedSubviews: [web, bar])
        stack.axis = .vertical
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        NSLayoutConstraint.activate([stack.leadingAnchor.constraint(equalTo: view.leadingAnchor),
                                     stack.trailingAnchor.constraint(equalTo: view.trailingAnchor),
                                     stack.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
                                     stack.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor)])
        toolbar(canScan: false)
        #if CAMPUS_STORE_PREVIEWS && targetEnvironment(simulator)
        if CampusService.preview != nil { return }
        #endif
        if openedPage == nil { web.load(initialRequest) }
    }

    private func toolbar(canScan: Bool) {
        back.isEnabled = web.canGoBack
        var entries = [back, UIBarButtonItem(barButtonSystemItem: .flexibleSpace, target: nil, action: nil)]
        if canScan { entries.append(scan) }
        entries.append(UIBarButtonItem(barButtonSystemItem: .refresh, target: self, action: #selector(reloadPage)))
        bar.setItems(entries, animated: false)
    }
    @objc private func goBack() { web.goBack() }
    @objc private func reloadPage() { if web.url == nil { web.load(initialRequest) } else { web.reload() } }

    private func absencePage(_ url: URL?) -> Bool {
        guard role == .student, let url, CampusService.trusted(url) else { return false }
        return url.path.hasPrefix("/espace/absences/")
    }
    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        toolbar(canScan: false)
    }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        let page = web.url
        toolbar(canScan: false)
        if absencePage(page), VNDocumentCameraViewController.isSupported {
            web.evaluateJavaScript("!!document.querySelector('input[type=file][name=documents]')") { [weak self] value, _ in
                guard let self, self.web.url == page else { return }
                self.toolbar(canScan: value as? Bool == true)
            }
        }
        guard let page, CampusService.trusted(page) else { return }
        if page.path.hasSuffix("/connexion") {
            PlanningAlerts.reset()
            if role == .student { studentSession(false) }
        } else if role == .student, page.path.hasPrefix("/espace/") {
            // The marker is present only after sign-in and the initial password change.
            // It is a navigation hint. Every native request rechecks the server session.
            web.evaluateJavaScript("!!document.querySelector('[data-hub][data-csrf]')") { [weak self] value, _ in
                guard let self, self.web.url == page, value as? Bool == true else { return }
                self.studentSession(true)
            }
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let e = error as NSError
        if e.domain == NSURLErrorDomain && e.code == NSURLErrorCancelled { return }
        guard view.window != nil else { return }
        notice("Impossible de charger l’espace", "Vérifiez votre connexion, puis touchez le bouton d’actualisation.")
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        let main = action.targetFrame?.isMainFrame ?? true
        if CampusService.trusted(url) {
            if main, role == .student, url.path.hasPrefix("/espace/documents/carte-etudiante"),
               ["pkpass", "pkpasses"].contains(url.pathExtension) {
                decisionHandler(.cancel)
                let sides = url.pathExtension == "pkpasses" ? CardSide.allCases : [url.lastPathComponent == "verso.pkpass" ? .verso : .recto]
                presentWallet(sides)
                return
            }
            if action.shouldPerformDownload { decisionHandler(.download); return }
            if action.targetFrame == nil { decisionHandler(.cancel); web.load(action.request); return }
            decisionHandler(.allow)
            return
        }
        if url.absoluteString == "about:blank" { decisionHandler(.allow); return }
        if !main && url.scheme == "https" { decisionHandler(.allow); return }
        decisionHandler(.cancel)
        if main && action.navigationType == .linkActivated && ["https", "mailto", "tel"].contains(url.scheme ?? "") {
            UIApplication.shared.open(url)
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let disposition = (response.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition") ?? ""
        if response.isForMainFrame, let url = response.response.url, CampusService.trusted(url),
           (!response.canShowMIMEType || disposition.lowercased().hasPrefix("attachment")) {
            decisionHandler(.download)
        } else { decisionHandler(.allow) }
    }
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }
    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
                  completionHandler: @escaping (URL?) -> Void) {
        guard let url = response.url, CampusService.trusted(url), view.window != nil else { completionHandler(nil); return }
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false,
                                                    attributes: [.protectionKey: FileProtectionType.complete])
            let name = (suggestedFilename as NSString).lastPathComponent
            let destination = folder.appendingPathComponent(["", ".", ".."].contains(name) ? "Document" : name)
            destinations[ObjectIdentifier(download)] = destination
            completionHandler(destination)
        } catch { completionHandler(nil); notice("Téléchargement impossible", error.localizedDescription) }
    }
    func downloadDidFinish(_ download: WKDownload) {
        guard let file = destinations.removeValue(forKey: ObjectIdentifier(download)) else { return }
        let clean = { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
        guard view.window != nil else { _ = clean(); return }
        let share = UIActivityViewController(activityItems: [file], applicationActivities: nil)
        share.popoverPresentationController?.sourceView = bar
        share.popoverPresentationController?.sourceRect = bar.bounds
        share.completionWithItemsHandler = { _, _, _, _ in _ = clean() }
        present(share, animated: true)
    }
    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        if let file = destinations.removeValue(forKey: ObjectIdentifier(download)) {
            try? FileManager.default.removeItem(at: file.deletingLastPathComponent())
        }
        if view.window != nil { notice("Téléchargement interrompu", error.localizedDescription) }
    }

    private func presentWallet(_ sides: [CardSide]) {
        guard !activeWallet else { return }
        activeWallet = true
        Task { @MainActor in
            defer { activeWallet = false }
            do {
                let sheet = try await WalletSheet.load(sides)
                guard view.window != nil else { return }
                sheet.controller.delegate = self
                present(sheet.controller, animated: true)
            } catch { if view.window != nil { notice("Cartes Apple", error.localizedDescription) } }
        }
    }
    func addPassesViewControllerDidFinish(_ controller: PKAddPassesViewController) { controller.dismiss(animated: true) }

    @objc private func startScan() {
        guard absencePage(web.url), VNDocumentCameraViewController.isSupported else { return }
        scanPage = web.url
        let camera = VNDocumentCameraViewController()
        camera.delegate = self
        present(camera, animated: true)
    }
    func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) {
        scanPage = nil; controller.dismiss(animated: true)
    }
    func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFailWithError error: Error) {
        scanPage = nil; controller.dismiss(animated: true) { self.notice("Scanner indisponible", error.localizedDescription) }
    }
    func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFinishWith scanned: VNDocumentCameraScan) {
        let original = scanPage
        scanPage = nil
        controller.dismiss(animated: true) {
            guard self.absencePage(original), original == self.web.url else { return }
            guard (1...15).contains(scanned.pageCount) else {
                self.notice("Justificatif trop long", "Scannez entre 1 et 15 pages par document."); return
            }
            let size = CGRect(x: 0, y: 0, width: 595, height: 842)
            let pdf = UIGraphicsPDFRenderer(bounds: size).pdfData { pdf in
                for index in 0..<scanned.pageCount {
                    autoreleasepool {
                        let image = scanned.imageOfPage(at: index)
                        let factor = min(size.width / image.size.width, size.height / image.size.height)
                        let rect = CGRect(x: (size.width - image.size.width * factor) / 2,
                                          y: (size.height - image.size.height * factor) / 2,
                                          width: image.size.width * factor, height: image.size.height * factor)
                        pdf.beginPage()
                        let options = UIGraphicsImageRendererFormat()
                        options.scale = 2; options.opaque = true
                        let reduced = UIGraphicsImageRenderer(size: rect.size, format: options).image { _ in
                            image.draw(in: CGRect(origin: .zero, size: rect.size))
                        }
                        if let jpeg = reduced.jpegData(compressionQuality: 0.72), let page = UIImage(data: jpeg) { page.draw(in: rect) }
                    }
                }
            }
            guard pdf.count <= 10 * 1024 * 1024 else { self.notice("Document trop volumineux", "Le maximum est de 10 Mo par fichier."); return }
            let script = """
                if (location.href !== page) return false;
                const input = document.querySelector('input[type=file][name=documents]');
                if (!input || input.files.length + Number(input.dataset.existingFiles || 0) >= 5) return false;
                const bytes = Uint8Array.from(atob(content), c => c.charCodeAt(0));
                if (Array.from(input.files).reduce((sum, f) => sum + f.size, bytes.length) > 20 * 1024 * 1024) return false;
                const selected = new DataTransfer();
                for (const file of input.files) selected.items.add(file);
                selected.items.add(new File([bytes], 'Justificatif-' + Date.now() + '.pdf', {type: 'application/pdf'}));
                input.files = selected.files;
                input.dispatchEvent(new Event('change', {bubbles:true}));
                return true;
                """
            self.web.callAsyncJavaScript(script, arguments: ["page": original!.absoluteString, "content": pdf.base64EncodedString()],
                                         in: nil, in: .page) { result in
                if case .success(let value) = result, value as? Bool == true { return }
                self.notice("Document non ajouté", "Vérifiez les fichiers déjà joints et les limites du formulaire.")
            }
        }
    }
    private func notice(_ title: String, _ detail: String) {
        guard view.window != nil, presentedViewController == nil else { return }
        let alert = UIAlertController(title: title, message: detail, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "Fermer", style: .default))
        present(alert, animated: true)
    }
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        guard let url = frame.request.url, CampusService.trusted(url), presentedViewController == nil, view.window != nil else {
            completionHandler(false); return
        }
        let alert = UIAlertController(title: "Intégrale Academy", message: message, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "Annuler", style: .cancel) { _ in completionHandler(false) })
        alert.addAction(UIAlertAction(title: "Confirmer", style: .default) { _ in completionHandler(true) })
        present(alert, animated: true)
    }
}
