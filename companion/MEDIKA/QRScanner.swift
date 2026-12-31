// Camera frames stay in AVFoundation. Only a QR string crosses to the view;
// scanning never opens a URL, writes a photo or copies to the clipboard.
import AVFoundation
import SwiftUI

struct QRScanner: UIViewRepresentable {
    enum Outcome: Sendable { case found(String), unavailable }
    let receive: @MainActor @Sendable (Outcome) -> Void

    final class Viewfinder: UIView {
        override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
        var preview: AVCaptureVideoPreviewLayer { layer as! AVCaptureVideoPreviewLayer }
    }

    // AVFoundation requires a serial queue for configuration, starting and
    // stopping. Only the preview layer and immutable callbacks touch the UI.
    final class Camera: NSObject, AVCaptureMetadataOutputObjectsDelegate, @unchecked Sendable {
        let session = AVCaptureSession()
        private let work = DispatchQueue(label: "com.medika.camera", qos: .userInitiated)
        private let receive: @MainActor @Sendable (Outcome) -> Void
        private var complete = false

        init(receive: @escaping @MainActor @Sendable (Outcome) -> Void) { self.receive = receive }

        func start() {
            work.async { [self] in
                guard !complete else { return }
                let output = AVCaptureMetadataOutput()
                guard let device = AVCaptureDevice.default(for: .video),
                      let input = try? AVCaptureDeviceInput(device: device),
                      session.canAddInput(input) else { finish(.unavailable); return }
                session.addInput(input)
                guard session.canAddOutput(output) else { finish(.unavailable); return }
                session.addOutput(output)
                guard output.availableMetadataObjectTypes.contains(.qr) else { finish(.unavailable); return }
                output.setMetadataObjectsDelegate(self, queue: work)
                output.metadataObjectTypes = [.qr]
                session.startRunning()
                if !session.isRunning { finish(.unavailable) }
            }
        }

        func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput metadataObjects: [AVMetadataObject],
                            from connection: AVCaptureConnection) {
            guard !complete else { return }
            for case let obj as AVMetadataMachineReadableCodeObject in metadataObjects {
                if obj.type == .qr, let text = obj.stringValue {
                    finish(.found(text))
                    break
                }
            }
        }

        private func finish(_ outcome: Outcome?) {
            guard !complete else { return }
            complete = true
            if session.isRunning { session.stopRunning() }
            if let outcome { Task { @MainActor [receive] in receive(outcome) } }
        }

        func stop() { work.async { [self] in finish(nil) } }
    }

    func makeCoordinator() -> Camera { Camera(receive: receive) }

    func makeUIView(context: Context) -> Viewfinder {
        let view = Viewfinder()
        view.preview.videoGravity = .resizeAspectFill
        view.preview.session = context.coordinator.session
        context.coordinator.start()
        return view
    }

    func updateUIView(_ view: Viewfinder, context: Context) {}

    static func dismantleUIView(_ view: Viewfinder, coordinator: Camera) {
        view.preview.session = nil
        coordinator.stop()
    }
}
