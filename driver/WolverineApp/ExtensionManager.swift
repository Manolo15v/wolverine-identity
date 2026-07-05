import Foundation
import SystemExtensions
import os.log

/// Submits OSSystemExtensionRequests for the dext and publishes progress for the UI.
final class ExtensionManager: NSObject, ObservableObject, OSSystemExtensionRequestDelegate {
    static let dextIdentifier = "com.openwolverine.WolverineApp.WolverineDriver"

    @Published var status = "idle"

    private let log = Logger(subsystem: "com.openwolverine.WolverineApp", category: "activation")

    func activate() {
        status = "activation requested…"
        let request = OSSystemExtensionRequest.activationRequest(
            forExtensionWithIdentifier: Self.dextIdentifier, queue: .main)
        request.delegate = self
        OSSystemExtensionManager.shared.submitRequest(request)
    }

    func deactivate() {
        status = "deactivation requested…"
        let request = OSSystemExtensionRequest.deactivationRequest(
            forExtensionWithIdentifier: Self.dextIdentifier, queue: .main)
        request.delegate = self
        OSSystemExtensionManager.shared.submitRequest(request)
    }

    // MARK: OSSystemExtensionRequestDelegate

    func request(_ request: OSSystemExtensionRequest,
                 actionForReplacingExtension existing: OSSystemExtensionProperties,
                 withExtension ext: OSSystemExtensionProperties)
        -> OSSystemExtensionRequest.ReplacementAction
    {
        // Rebuild-and-reactivate iteration: always replace the installed copy.
        log.info("replacing \(existing.bundleShortVersion) with \(ext.bundleShortVersion)")
        return .replace
    }

    func requestNeedsUserApproval(_ request: OSSystemExtensionRequest) {
        status = "awaiting approval — System Settings › Privacy & Security › Driver Extensions"
        log.info("needs user approval")
    }

    func request(_ request: OSSystemExtensionRequest,
                 didFinishWithResult result: OSSystemExtensionRequest.Result) {
        switch result {
        case .completed:
            status = "activated"
        case .willCompleteAfterReboot:
            status = "will complete after reboot"
        @unknown default:
            status = "finished (result \(result.rawValue))"
        }
        log.info("finished with result \(result.rawValue)")
    }

    func request(_ request: OSSystemExtensionRequest, didFailWithError error: Error) {
        status = "failed: \(error.localizedDescription)"
        log.error("failed: \(error.localizedDescription)")
    }
}
