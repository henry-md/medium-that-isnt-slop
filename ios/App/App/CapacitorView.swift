import SwiftUI
import Capacitor
import WebKit
import GoogleSignIn

private final class ReaderBridge: CAPBridgeViewController {
    override func capacitorDidLoad() {
        bridge?.registerPluginInstance(ReaderGoogle())
    }

    override func webViewConfiguration(for instanceConfiguration: InstanceConfiguration) -> WKWebViewConfiguration {
        let config = super.webViewConfiguration(for: instanceConfiguration)
        #if targetEnvironment(simulator)
        config.applicationNameForUserAgent = "NotSlopSimulator"
        #endif
        return config
    }
}

public struct CapacitorView: UIViewControllerRepresentable {
    public func makeUIViewController(context: Context) -> CAPBridgeViewController {
        ReaderBridge()
    }

    public func updateUIViewController(_ vc: CAPBridgeViewController, context: Context) {}
}

@objc(ReaderGoogle)
final class ReaderGoogle: CAPPlugin, CAPBridgedPlugin {
    let identifier = "ReaderGoogle"
    let jsName = "ReaderGoogle"
    let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "signIn", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "signOut", returnType: CAPPluginReturnPromise)
    ]

    @objc func signIn(_ call: CAPPluginCall) {
        Task { @MainActor in
            guard let presenter = bridge?.viewController else {
                call.reject("Can’t open Google Sign-In.")
                return
            }
            do {
                let result = try await GIDSignIn.sharedInstance.signIn(withPresenting: presenter)
                guard let idToken = result.user.idToken?.tokenString else {
                    call.reject("Google didn’t return an ID token.")
                    return
                }
                // Never forward the Google credential to a user-configured server.
                let endpoint = URL(string: "https://backend-production-cbc05716.up.railway.app/api/auth/google")!
                var request = URLRequest(url: endpoint)
                request.httpMethod = "POST"
                request.setValue("application/json", forHTTPHeaderField: "Content-Type")
                request.httpBody = try JSONEncoder().encode(["id_token": idToken])
                let (data, response) = try await URLSession.shared.data(for: request)
                guard (response as? HTTPURLResponse)?.statusCode == 200 else {
                    call.reject("The library couldn’t verify this Google account.")
                    return
                }
                struct Session: Decodable { let device_token: String }
                let session = try JSONDecoder().decode(Session.self, from: data)
                call.resolve(["device_token": session.device_token])
            } catch {
                call.reject("Google sign-in didn’t finish.")
            }
        }
    }

    @objc func signOut(_ call: CAPPluginCall) {
        Task { @MainActor in
            GIDSignIn.sharedInstance.signOut()
            call.resolve()
        }
    }
}
