import SwiftUI
import PassKit

enum CardSide: String, CaseIterable, Identifiable {
    case recto, verso
    var id: String { rawValue }
    var name: String { rawValue.capitalized }
    func url(_ extensionName: String) -> URL {
        CampusService.url("/espace/documents/carte-etudiante/\(rawValue).\(extensionName)")
    }
}

struct WalletSheet: Identifiable {
    let id = UUID()
    let controller: PKAddPassesViewController

    @MainActor static func load(_ sides: [CardSide]) async throws -> WalletSheet {
        guard PKAddPassesViewController.canAddPasses() else { throw CampusIssue.wallet }
        var passes: [PKPass] = []
        for side in sides {
            let bytes = try await CampusService.data(at: side.url("pkpass"), type: "application/vnd.apple.pkpass")
            let pass = try PKPass(data: bytes)
            guard pass.passTypeIdentifier == "pass.com.integraleacademy.etudiant" else { throw CampusIssue.invalid }
            passes.append(pass)
        }
        guard let controller = PKAddPassesViewController(passes: passes) else { throw CampusIssue.wallet }
        return WalletSheet(controller: controller)
    }
}

struct WalletView: UIViewControllerRepresentable {
    let sheet: WalletSheet
    @Environment(\.dismiss) private var dismiss
    func makeCoordinator() -> Coordinator { Coordinator(done: { dismiss() }) }
    func makeUIViewController(context: Context) -> PKAddPassesViewController {
        sheet.controller.delegate = context.coordinator
        return sheet.controller
    }
    func updateUIViewController(_ controller: PKAddPassesViewController, context: Context) {}
    final class Coordinator: NSObject, PKAddPassesViewControllerDelegate {
        let done: () -> Void
        init(done: @escaping () -> Void) { self.done = done }
        func addPassesViewControllerDidFinish(_ controller: PKAddPassesViewController) { done() }
    }
}

private final class CardCanvas: UIScrollView, UIScrollViewDelegate {
    private let artwork = UIImageView()
    private var fittedSize = CGSize.zero
    init(image: UIImage) {
        super.init(frame: .zero)
        artwork.image = image
        artwork.contentMode = .scaleAspectFit
        addSubview(artwork)
        artwork.frame = CGRect(origin: .zero, size: image.size)
        contentSize = image.size
        delegate = self
        contentInsetAdjustmentBehavior = .never
        showsHorizontalScrollIndicator = false
        showsVerticalScrollIndicator = false
        let tap = UITapGestureRecognizer(target: self, action: #selector(toggleZoom(_:)))
        tap.numberOfTapsRequired = 2
        addGestureRecognizer(tap)
    }
    required init?(coder: NSCoder) { return nil }
    override func layoutSubviews() {
        super.layoutSubviews()
        guard let size = artwork.image?.size, bounds.width > 0, bounds.height > 0 else { return }
        if fittedSize != bounds.size {
            fittedSize = bounds.size
            let fit = min(bounds.width / size.width, bounds.height / size.height)
            minimumZoomScale = fit
            maximumZoomScale = fit * 6
            zoomScale = fit
        }
        let x = max(0, (bounds.width - contentSize.width) / 2)
        let y = max(0, (bounds.height - contentSize.height) / 2)
        let inset = UIEdgeInsets(top: y, left: x, bottom: y, right: x)
        if contentInset != inset { contentInset = inset }
    }
    func viewForZooming(in scrollView: UIScrollView) -> UIView? { artwork }
    @objc private func toggleZoom(_ tap: UITapGestureRecognizer) {
        if zoomScale > minimumZoomScale * 1.1 { setZoomScale(minimumZoomScale, animated: true); return }
        let point = tap.location(in: artwork)
        let scale = minimumZoomScale * 2.5
        let size = CGSize(width: bounds.width / scale, height: bounds.height / scale)
        zoom(to: CGRect(x: point.x - size.width / 2, y: point.y - size.height / 2, width: size.width, height: size.height), animated: true)
    }
}

private struct ZoomCard: UIViewRepresentable {
    let image: UIImage
    func makeUIView(context: Context) -> CardCanvas { CardCanvas(image: image) }
    func updateUIView(_ uiView: CardCanvas, context: Context) {}
}

struct StudentCardView: View {
    let openSpace: () -> Void
    @State private var side = CardSide.recto
    @State private var picture: UIImage?
    @State private var specimen = false
    @State private var message: String?
    @State private var retry = 0
    @State private var wallet: WalletSheet?
    @State private var walletError: String?
    @State private var adding = false
    @State private var fullScreen = false

    init(openSpace: @escaping () -> Void) {
        self.openSpace = openSpace
        #if CAMPUS_STORE_PREVIEWS && targetEnvironment(simulator)
        if CampusService.preview == "verso" { _side = State(initialValue: .verso) }
        #endif
    }

    var body: some View {
        VStack(spacing: 12) {
            Picker("Face de la carte", selection: $side) {
                ForEach(CardSide.allCases) { Text($0.name).tag($0) }
            }.pickerStyle(.segmented).padding(.horizontal)
            if let picture {
                ZoomCard(image: picture).id(side).accessibilityLabel("Carte d’étudiant des métiers, \(side.name)")
                Button { fullScreen = true } label: { Label("Plein écran", systemImage: "arrow.up.left.and.arrow.down.right") }
                if specimen {
                    Label("Carte de démonstration · Ajout à Cartes indisponible", systemImage: "info.circle")
                        .font(.footnote).foregroundStyle(.secondary).padding(.horizontal)
                } else if PKAddPassesViewController.canAddPasses() {
                    Button { addToWallet() } label: { Label("Ajouter les deux faces à Cartes", systemImage: "wallet.pass") }.disabled(adding)
                }
                Text("Écartez deux doigts pour agrandir les informations.").font(.footnote).foregroundStyle(.secondary)
            } else if let message {
                Spacer()
                Text(message).multilineTextAlignment(.center).padding()
                Button("Ouvrir mon espace", action: openSpace)
                Button("Réessayer") { retry += 1 }
                Spacer()
            } else { Spacer(); ProgressView("Chargement de la carte…"); Spacer() }
        }
        .padding(.vertical, 12)
        .task(id: "\(side.rawValue)-\(retry)") {
            let requested = side
            picture = nil; message = nil
            do {
                let card = try await CampusService.download(at: requested.url("png"), type: "image/png")
                guard let image = UIImage(data: card.data) else { throw CampusIssue.invalid }
                if !Task.isCancelled && side == requested {
                    specimen = card.specimen
                    picture = image
                }
            } catch { if !Task.isCancelled { message = error.localizedDescription } }
        }
        .sheet(item: $wallet) { WalletView(sheet: $0) }
        .fullScreenCover(isPresented: $fullScreen) {
            VStack {
                HStack { Spacer(); Button("Fermer") { fullScreen = false } }.padding(.horizontal)
                Picker("Face", selection: $side) { ForEach(CardSide.allCases) { Text($0.name).tag($0) } }
                    .pickerStyle(.segmented).padding(.horizontal)
                if let picture { ZoomCard(image: picture).id(side) }
                else if let message { Text(message).padding(); Spacer() }
                else { Spacer(); ProgressView(); Spacer() }
            }
        }
        .alert("Cartes Apple", isPresented: Binding(get: { walletError != nil }, set: { if !$0 { walletError = nil } })) {
            Button("Fermer") { walletError = nil }
        } message: { Text(walletError ?? "") }
    }
    private func addToWallet() {
        adding = true
        Task { @MainActor in
            defer { adding = false }
            do { wallet = try await WalletSheet.load(CardSide.allCases) }
            catch { walletError = error.localizedDescription }
        }
    }
}
