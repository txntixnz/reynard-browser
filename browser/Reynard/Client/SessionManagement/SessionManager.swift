//
//  SessionManager.swift
//  Reynard
//
//  Created by Minh Ton on 18/6/26.
//

import Foundation
import GeckoView
import UIKit

final class SessionManager {
    struct SessionHandoff {
        let pageBackgroundColor: UIColor?
        let websiteModeOverrides: [String: Bool]?
    }
    
    private let sessionSettings: SessionSettingsManager
    private let tabStore: TabManagementStore
    private let permissionStore: SitePermissionStore
    let universalLinkManager = UniversalLinkManager()
    let trackingProtection: TrackingProtectionManager
    
    private var sessionsRequestedActive: [ObjectIdentifier: GeckoSession] = [:]
    private var formDataPriorityTasks: [ObjectIdentifier: Task<Void, Never>] = [:]
    private var pageBackgroundColors: [ObjectIdentifier: UIColor] = [:]
    private var isApplicationForeground = true
    private(set) var isApplicationActive = true
    private var sessionStateBackgroundTask = UIBackgroundTaskIdentifier.invalid
    private var livePageBackgroundTask: LivePageBackgroundTask?
    private weak var backgroundPageSession: GeckoSession?
    
    var isForeground: Bool {
        return isApplicationForeground
    }
    
    init(
        sessionSettings: SessionSettingsManager = SessionSettingsManager(),
        tabStore: TabManagementStore = .shared,
        permissionStore: SitePermissionStore = .shared,
        trackingProtection: TrackingProtectionManager = TrackingProtectionManager()
    ) {
        self.sessionSettings = sessionSettings
        self.tabStore = tabStore
        self.permissionStore = permissionStore
        self.trackingProtection = trackingProtection
    }
    
    // MARK: - Session Creation
    
    func createSession(
        url: String?,
        tabID: UUID?,
        isPrivate: Bool,
        isAddonPopup: Bool = false,
        opening: SessionOpening,
        delegates: SessionDelegates
    ) -> GeckoSession {
        let session = GeckoSession(
            settings: sessionSettings.settings(for: url, tabID: tabID),
            isPrivateMode: isPrivate,
            isAddonPopup: isAddonPopup
        )
        bindDelegates(to: session, delegates: delegates)
        
        if case let .immediate(windowID) = opening {
            session.open(windowId: windowID)
            deactivate(session)
        }
        return session
    }
    
    func bindDelegates(to session: GeckoSession, delegates: SessionDelegates) {
        session.contentDelegate = delegates.content
        session.contentBlockingDelegate = trackingProtection
        session.navigationDelegate = delegates.navigation
        session.historyDelegate = delegates.history
        session.permissionDelegate = delegates.permission
        session.progressDelegate = delegates.progress
        session.scrollDelegate = delegates.scroll
        session.promptDelegate = delegates.prompt
        session.printDelegate = delegates.print
        session.selectionActionDelegate = delegates.selectionAction
        session.mediaSessionDelegate = delegates.mediaSession
    }
    
    func adopt(
        _ session: GeckoSession,
        asTab tabID: UUID,
        url: String,
        delegates: SessionDelegates
    ) {
        deactivate(session)
        bindDelegates(to: session, delegates: delegates)
        updateSettings(of: session, for: url, tabID: tabID)
    }
    
    // MARK: - Session Lifecycle
    
    func open(_ session: GeckoSession, windowID: String? = nil) {
        session.open(windowId: windowID)
    }
    
    func activate(_ session: GeckoSession) {
        guard session.isOpen() else {
            return
        }
        formDataPriorityTasks.removeValue(forKey: ObjectIdentifier(session))?.cancel()
        sessionsRequestedActive[ObjectIdentifier(session)] = session
        session.setActive(isApplicationForeground || backgroundPageSession === session)
        session.setFocused(true)
    }
    
    func deactivate(_ session: GeckoSession) {
        if backgroundPageSession === session { endBackgroundPageActivity() }
        let wasActive = sessionsRequestedActive.removeValue(forKey: ObjectIdentifier(session)) != nil
        guard session.isOpen() else {
            return
        }
        session.setFocused(false)
        session.setActive(false)
        
        if wasActive {
            prioritizeIfContainsFormData(session)
        }
    }
    
    private func prioritizeIfContainsFormData(_ session: GeckoSession) {
        let identifier = ObjectIdentifier(session)
        formDataPriorityTasks[identifier]?.cancel()
        formDataPriorityTasks[identifier] = Task { @MainActor [weak self, weak session] in
            guard let session,
                  !Task.isCancelled,
                  let containsFormData = try? await session.containsFormData(),
                  !Task.isCancelled else {
                return
            }
            
            session.setPriorityHint(containsFormData)
            if containsFormData {
                try? await Task.sleep(nanoseconds: 180_000_000_000)
                guard !Task.isCancelled else {
                    return
                }
                session.setPriorityHint(false)
            }
            self?.formDataPriorityTasks.removeValue(forKey: identifier)
        }
    }
    
    func detach(_ session: GeckoSession, forTab tabID: UUID) -> SessionHandoff {
        let identifier = ObjectIdentifier(session)
        deactivate(session)
        trackingProtection.removeSession(session)
        
        return SessionHandoff(
            pageBackgroundColor: pageBackgroundColors.removeValue(forKey: identifier),
            websiteModeOverrides: sessionSettings.websiteMode.takeWebsiteOverrides(for: tabID)
        )
    }
    
    func attach(
        _ session: GeckoSession,
        asTab tabID: UUID,
        handoff: SessionHandoff,
        delegates: SessionDelegates
    ) {
        let identifier = ObjectIdentifier(session)
        pageBackgroundColors[identifier] = handoff.pageBackgroundColor
        sessionSettings.websiteMode.restoreWebsiteOverrides(handoff.websiteModeOverrides, for: tabID)
        bindDelegates(to: session, delegates: delegates)
        
        Task { @MainActor [weak self] in
            await self?.trackingProtection.refreshBlockedTrackers(for: session)
        }
    }
    
    // MARK: - Application Lifecycle
    
    func setApplicationForeground(_ isForeground: Bool) {
        guard isApplicationForeground != isForeground else {
            return
        }
        isApplicationForeground = isForeground
        for session in sessionsRequestedActive.values {
            session.setActive(isForeground || backgroundPageSession === session)
        }
    }
    
    func applicationWillResignActive() {
        isApplicationActive = false
        persistSessionState()
    }
    
    func applicationDidBecomeActive() {
        isApplicationActive = true
        // Recover even if UIKit coalesced a foreground transition.
        setApplicationForeground(true)
        endBackgroundPageActivity()
    }

    func beginBackgroundPageActivity(for session: GeckoSession) {
        guard isApplicationActive, session.isOpen() else { return }
        if backgroundPageSession === session { return }
        endBackgroundPageActivity()
        let task = LivePageBackgroundTask()
        livePageBackgroundTask = task
        backgroundPageSession = session
        if !task.start(onEnd: { [weak self] in self?.endBackgroundPageActivity() }) {
            endBackgroundPageActivity()
        }
    }

    private func endBackgroundPageActivity() {
        let task = livePageBackgroundTask
        let session = backgroundPageSession
        livePageBackgroundTask = nil
        backgroundPageSession = nil
        task?.stop()
        if !isApplicationForeground, let session {
            session.setActive(false)
        }
    }
    
    // MARK: - Session State Persistence
    
    private func persistSessionState() {
        // Save the last known snapshot even if a suspended/crashed content
        // process never answers the asynchronous state-flush request.
        tabStore.flushPendingWrites()
        guard sessionStateBackgroundTask == .invalid else {
            return
        }
        let sessions = Array(sessionsRequestedActive.values)
        sessionStateBackgroundTask = UIApplication.shared.beginBackgroundTask(
            withName: "Session State Persistence"
        ) { [weak self] in
            self?.endSessionStateBackgroundTask()
        }
        Task { @MainActor [weak self] in
            guard let self else {
                return
            }
            defer {
                tabStore.flushPendingWrites()
                endSessionStateBackgroundTask()
            }
            do {
                for session in sessions where session.isOpen() {
                    try await session.flushSessionState()
                }
            } catch {
                NSLog("Failed to persist session state before suspension: %@", "\(error)")
            }
        }
    }
    
    private func endSessionStateBackgroundTask() {
        guard sessionStateBackgroundTask != .invalid else {
            return
        }
        UIApplication.shared.endBackgroundTask(sessionStateBackgroundTask)
        sessionStateBackgroundTask = .invalid
    }
    
    // MARK: - Session Cleanup
    
    func close(_ session: GeckoSession) {
        deactivate(session)
        formDataPriorityTasks.removeValue(forKey: ObjectIdentifier(session))?.cancel()
        trackingProtection.removeSession(session)
        permissionStore.removePrivateActions(for: session)
        pageBackgroundColors.removeValue(forKey: ObjectIdentifier(session))
        session.close()
    }
    
    func discard(_ session: GeckoSession, forTab tabID: UUID, keepingHistory: Bool = false) {
        sessionSettings.websiteMode.clearWebsiteOverrides(for: tabID)
        if !keepingHistory {
            NavigationHistoryStore.shared.removeThumbnails(for: tabID)
        }
        close(session)
    }
    
    // MARK: - Page Background Color
    
    func pageBackgroundColor(for session: GeckoSession) -> UIColor {
        return pageBackgroundColors[ObjectIdentifier(session)] ?? .systemBackground
    }
    
    func setPageBackgroundColor(_ color: UIColor, for session: GeckoSession) {
        pageBackgroundColors[ObjectIdentifier(session)] = color
    }
    
    // MARK: - Website Settings
    
    func updateSettings(of session: GeckoSession, for url: String, tabID: UUID?) {
        session.updateSettings(sessionSettings.settings(for: url, tabID: tabID))
    }
    
    func setPageZoom(_ level: Int, of session: GeckoSession, for url: String, tabID: UUID?) {
        sessionSettings.pageZoom.save(level, for: url)
        updateSettings(of: session, for: url, tabID: tabID)
    }
    
    func isDesktopMode(for url: String, tabID: UUID) -> Bool? {
        return sessionSettings.websiteMode.isDesktopMode(for: url, tabID: tabID)
    }
    
    func toggleWebsiteMode(for url: String, tabID: UUID) -> WebsiteModeAction? {
        return sessionSettings.websiteMode.toggleWebsiteMode(for: url, tabID: tabID)
    }
    
    func needsSettingsUpdate(
        to session: GeckoSession,
        currentURL: String?,
        requestedURL: String,
        tabID: UUID
    ) -> Bool {
        sessionSettings.needsUpdate(
            for: session,
            currentURL: currentURL,
            requestedURL: requestedURL,
            tabID: tabID
        )
    }
}
