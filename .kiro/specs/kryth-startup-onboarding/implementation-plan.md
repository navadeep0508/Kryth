# Implementation Plan: KRYTH Startup & Onboarding

## Implementation Phases

### Phase 1: Core Infrastructure (Week 1)

#### 1.1 Splash Screen Foundation

| Task | File | Dependencies | Status |
|------|------|--------------|--------|
| Create `KrythLogoAnimation` component | `src/components/KrythLogoAnimation.tsx` | `motion`, `kryth-logo.png` | New |
| Create `StartupStatus` component | `src/components/StartupStatus.tsx` | `theme.ts` | New |
| Create `KrythSplashScreen` component | `src/components/KrythSplashScreen.tsx` | Logo, Status, `theme.ts` | New |
| Integrate splash into `index.react.tsx` | `src/index.react.tsx` | Splash component | Modify |

**Implementation Notes:**
- Use existing `motion` library for animations
- Splash must appear before React renders; use inline script in `index.html` to hide root div until splash renders
- Splash should be full-screen overlay with `z-index: 1000`
- Status should be subtle, bottom-right aligned

#### 1.2 Onboarding State Management

| Task | File | Dependencies | Status |
|------|------|--------------|--------|
| Add onboarding state to `krythStore` | `src/services/krythStore.ts` | Existing store | Modify |
| Create onboarding state loading | `src/services/onboarding.ts` | New file | New |
| Create onboarding persistence | `src/services/onboarding.ts` | New file | New |
| Add bridge state listeners | `src/services/onboarding.ts` | `krythClient` | New |

**Implementation Notes:**
- Store state in `localStorage` with key `kryth.onboarding`
- Check for existing config to skip onboarding (check `kryth-bridge` for API key + model)
- Load state before `KrythApp` renders

### Phase 2: Welcome & Navigation (Week 1)

#### 2.1 Welcome Step

| Task | File | Dependencies | Status |
|------|------|--------------|--------|
| Create `WelcomeStep` component | `src/components/WelcomeStep.tsx` | `theme.ts`, `KrythLogo` | New |
| Add navigation to workspace step | `src/components/WelcomeStep.tsx` | Step callback | New |
| Add continue button for existing config | `src/components/WelcomeStep.tsx` | Check onboarding state | New |

**Implementation Notes:**
- Show "Continue to KRYTH" only if `onboarding.completed` is false but config exists
- Check for `kryth-bridge` API key + model configuration

#### 2.2 Onboarding Shell

| Task | File | Dependencies | Status |
|------|------|--------------|--------|
| Create `OnboardingShell` component | `src/components/OnboardingShell.tsx` | `theme.ts`, steps | New |
| Create `OnboardingProgress` component | `src/components/OnboardingProgress.tsx` | `theme.ts` | New |
| Implement step navigation | `src/components/OnboardingShell.tsx` | Step state | New |
| Implement step validation | `src/components/OnboardingShell.tsx` | Step-specific validation | New |

**Implementation Notes:**
- Steps array: `["welcome", "workspace", "provider", "preferences", "completion"]`
- Allow backward navigation without losing state
- Validate each step before advancing (e.g., workspace must exist, provider must connect)

### Phase 3: Workspace Setup (Week 2)

#### 3.1 Workspace Step

| Task | File | Dependencies | Status |
|------|------|--------------|--------|
| Create `WorkspaceSetup` component | `src/components/WorkspaceSetup.tsx` | `krythNative` | New |
| Create `WorkspaceStep` container | `src/components/WorkspaceStep.tsx` | `theme.ts`, WorkspaceSetup | New |
| Implement folder picker | `src/components/WorkspaceSetup.tsx` | `krythNative.pickDirectory()` | New |
| Implement recent workspaces | `src/components/WorkspaceSetup.tsx` | `krythStore.recentWorkspaces` | New |
| Implement skip option | `src/components/WorkspaceStep.tsx` | Step callback | New |

**Implementation Notes:**
- Validate folder exists and is accessible before accepting
- Use native Windows folder picker via `@tauri-apps/plugin-dialog`
- Display truncated paths for long folder names
- Allow empty workspace (optional)

### Phase 4: Provider Setup (Week 2-3)

#### 4.1 Provider Step

| Task | File | Dependencies | Status |
|------|------|--------------|--------|
| Create `ProviderSetup` component | `src/components/ProviderSetup.tsx` | `krythClient` | New |
| Create `ConnectionStatus` component | `src/components/ConnectionStatus.tsx` | `theme.ts` | New |
| Create `ProviderStep` container | `src/components/ProviderStep.tsx` | `theme.ts`, ProviderSetup, ConnectionStatus | New |
| Implement provider list | `src/components/ProviderSetup.tsx` | `krythClient.listProviders()` | New |
| Implement provider-specific fields | `src/components/ProviderSetup.tsx` | Provider type mapping | New |
| Implement API key masking | `src/components/ProviderSetup.tsx` | Toggle input type | New |
| Implement test connection | `src/components/ConnectionStatus.tsx` | `krythClient.testConnection()` | New |
| Implement skip option | `src/components/ProviderStep.tsx` | Step callback | New |

**Implementation Notes:**
- Fetch providers from bridge: `list_providers` command
- Provider-specific fields: OpenAI needs `api_key`, Ollama needs `base_url` + optional `api_key`
- Show specific error messages: "Authentication failed", "Network error", "Invalid configuration"
- API keys must be masked by default
- Never log API keys or expose in debug output

### Phase 5: Preferences Setup (Week 3)

#### 5.1 Preferences Step

| Task | File | Dependencies | Status |
|------|------|--------------|--------|
| Create `ThemeSetup` component | `src/components/ThemeSetup.tsx` | `theme.ts` | New |
| Create `PreferencesStep` container | `src/components/PreferencesStep.tsx` | `theme.ts`, ThemeSetup | New |
| Implement theme selection | `src/components/ThemeSetup.tsx` | `setThemeMode()` | New |
| Implement startup behavior | `src/components/PreferencesStep.tsx` | User preference | New |

**Implementation Notes:**
- Theme options: Light, Dark, System
- Startup options: Restore workspace, Start with last project, Empty workspace
- Theme change should preview immediately and persist

### Phase 6: Completion & Transition (Week 3)

#### 6.1 Completion Step

| Task | File | Dependencies | Status |
|------|------|--------------|--------|
| Create `SummaryCard` component | `src/components/SummaryCard.tsx` | `theme.ts` | New |
| Create `CompletionStep` component | `src/components/CompletionStep.tsx` | `theme.ts`, SummaryCard | New |
| Implement finish behavior | `src/components/CompletionStep.tsx` | `completeOnboarding()` | New |
| Implement persistence | `src/components/CompletionStep.tsx` | `saveOnboardingState()` | New |
| Implement transition to main app | `src/components/CompletionStep.tsx` | Route change | New |

**Implementation Notes:**
- Show summary: workspace path, provider (if configured), model (if configured), theme
- Show optional config as "Not configured - Configure in Settings"
- On finish: save state, mark complete, start bridge, show main app
- Handle errors gracefully with retry option

### Phase 7: Integration & Testing (Week 4)

#### 7.1 Integration

| Task | File | Dependencies | Status |
|------|------|--------------|--------|
| Integrate splash into startup | `src/index.react.tsx` | `KrythSplashScreen` | Modify |
| Add onboarding to `KrythApp` | `src/kryth/KrythApp.tsx` | OnboardingShell | Modify |
| Add navigation guards | `src/kryth/KrythApp.tsx` | Onboarding state | Modify |
| Update routing | `src/kryth/KrythApp.tsx` | Onboarding steps | Modify |

**Implementation Notes:**
- Splash should appear immediately on load
- Onboarding should be rendered instead of main content
- Main app should only appear after onboarding completes

#### 7.2 Error Handling

| Task | File | Dependencies | Status |
|------|------|--------------|--------|
| Add error boundary to splash | `src/components/KrythSplashScreen.tsx` | Error state | New |
| Add error states to steps | `src/components/*.tsx` | Error prop | Modify |
| Add retry buttons | `src/components/*.tsx` | Retry callbacks | New |

**Implementation Notes:**
- Bridge failures: Show retry button on splash
- Workspace errors: Show error below path input
- Provider errors: Show error below test connection button
- All errors should allow user to recover

#### 7.3 Testing

| Task | File | Dependencies | Status |
|------|------|--------------|--------|
| Write unit tests for components | `src/components/*.test.tsx` | Vitest | New |
| Write integration tests | `src/__tests__/onboarding.test.tsx` | Vitest | New |
| Manual testing checklist | `docs/ONBOARDING_TEST_CHECKLIST.md` | Manual | New |

**Test Cases:**
- [ ] Splash appears immediately
- [ ] Logo animation is smooth
- [ ] Status indicators show real state
- [ ] Onboarding appears only once
- [ ] Resume works after restart
- [ ] Skip provider allows continuation
- [ ] Cancel folder picker keeps current
- [ ] Invalid workspace shows error
- [ ] Connection test makes real API call
- [ ] Theme changes immediately
- [ ] Back navigation preserves state
- [ ] Completion persists

## Files to Create (New)

| File | Purpose | Lines (est) |
|------|---------|-------------|
| `src/components/KrythLogoAnimation.tsx` | Animated logo component | ~100 |
| `src/components/StartupStatus.tsx` | Status indicator | ~50 |
| `src/components/KrythSplashScreen.tsx` | Splash container | ~150 |
| `src/components/OnboardingShell.tsx` | Onboarding container | ~200 |
| `src/components/OnboardingProgress.tsx` | Step progress | ~80 |
| `src/components/WelcomeStep.tsx` | Welcome screen | ~120 |
| `src/components/WorkspaceStep.tsx` | Workspace configuration | ~180 |
| `src/components/WorkspaceSetup.tsx` | Workspace form | ~150 |
| `src/components/ProviderStep.tsx` | Provider configuration | ~250 |
| `src/components/ProviderSetup.tsx` | Provider form | ~200 |
| `src/components/ConnectionStatus.tsx` | Connection feedback | ~80 |
| `src/components/PreferencesStep.tsx` | Preferences | ~150 |
| `src/components/ThemeSetup.tsx` | Theme selection | ~100 |
| `src/components/CompletionStep.tsx` | Final review | ~150 |
| `src/components/SummaryCard.tsx` | Summary display | ~80 |
| `src/services/onboarding.ts` | State management | ~200 |

**Total New Files**: 16
**Total New Lines**: ~2,200

## Files to Modify

| File | Change Type | Lines Added/Removed | Purpose |
|------|-------------|---------------------|---------|
| `src/index.react.tsx` | Wrap with splash | +30, -0 | Splash overlay |
| `src/kryth/KrythApp.tsx` | Add onboarding state | +200, -0 | Onboarding flow |
| `src/services/krythStore.ts` | Add onboarding fields | +50, -0 | State management |
| `src/app/theme.ts` | Add onboarding methods | +30, -0 | State persistence |

**Total Modified Files**: 4
**Total Changes**: ~310 lines

## Dependencies

### Existing (Already in Project)

| Package | Use |
|---------|-----|
| `motion` | Logo animation |
| `react` | Component rendering |
| `@tauri-apps/plugin-dialog` | Folder picker |
| `@tauri-apps/api` | Tauri IPC |

### No New Dependencies Required

## Risks and Mitigations

### Risk 1: Splash Screen Performance
**Description**: Splash screen might delay startup if React renders slowly
**Mitigation**: Use inline script in `index.html` to hide root div; show splash before React loads

### Risk 2: Bridge Connection Timeout
**Description**: Bridge might fail to start, causing splash to show indefinitely
**Mitigation**: Add timeout (60s) with retry button; show error state

### Risk 3: Configuration Overwrite
**Description**: Onboarding might overwrite existing configuration
**Mitigation**: Check for existing config; only show onboarding if incomplete

### Risk 4: Provider API Changes
**Description**: Provider registry might change structure
**Mitigation**: Use bridge API; handle errors gracefully

### Risk 5: Reduced Motion Conflict
**Description**: Animation might conflict with system settings
**Mitigation**: Check `prefers-reduced-motion`; disable animation if enabled

## Regression Considerations

### Existing Features to Test

| Feature | Test Strategy |
|---------|---------------|
| Bridge startup | Verify bridge still starts correctly |
| Provider configuration | Verify existing config not overwritten |
| Theme persistence | Verify theme settings preserved |
| Workspace management | Verify recent workspaces list preserved |
| Session restoration | Verify sessions still restore correctly |

### Rollback Plan

If issues are discovered:
1. Revert `src/index.react.tsx` to original
2. Remove onboarding components
3. Remove onboarding state from store
4. Clear `kryth.onboarding` from localStorage

## Deployment Strategy

### First Release
1. Merge to `main`
2. Build debug build
3. Test on clean Windows machine
4. Test on existing user machine
5. Deploy to production

### Monitoring
- [ ] Splash screen appears within 100ms
- [ ] Onboarding completion rate > 90%
- [ ] Error rate < 5%
- [ ] User feedback: positive

## Success Criteria

### Functional
- [ ] Splash screen appears immediately on launch
- [ ] Onboarding appears only on first launch
- [ ] All steps can be completed successfully
- [ ] Back navigation preserves state
- [ ] Skip options work correctly
- [ ] Configuration persists across restarts

### User Experience
- [ ] Splash animation is subtle and elegant
- [ ] All steps load within 5 minutes total
- [ ] Theme changes preview immediately
- [ ] Error messages are clear and helpful
- [ ] Keyboard navigation works
- [ ] Reduced motion is respected

### Technical
- [ ] No duplicate configuration storage
- [ ] API keys never exposed in logs
- [ ] All Tauri commands implemented
- [ ] Bridge integration complete
- [ ] Reduced motion support implemented
- [ ] Accessibility labels added

## Next Steps

1. **Phase 1**: Implement splash screen and state management
2. **Phase 2**: Implement welcome step and navigation
3. **Phase 3**: Implement workspace step
4. **Phase 4**: Implement provider step
5. **Phase 5**: Implement preferences step
6. **Phase 6**: Implement completion and transition
7. **Phase 7**: Integrate and test

**Estimated Duration**: 4 weeks
**Team Required**: 1-2 developers