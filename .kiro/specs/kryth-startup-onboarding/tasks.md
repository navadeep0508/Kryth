# Implementation Tasks: KRYTH Startup & Onboarding

## Pre-Implementation Verification

- [ ] Read all specification documents
- [ ] Verify `completeOnboarding()` exists in bridge service
- [ ] Verify `getOnboardingState()` exists in bridge service
- [ ] Verify `listProviders()` exists in bridge service
- [ ] Verify `testConnection()` exists in bridge service
- [ ] Verify `krythNative.pickDirectory()` implementation
- [ ] Verify secure credential storage approach (keyring_store.py)
- [ ] Verify `prefers-reduced-motion` support in CSS

## Phase A — Startup and Splash Screen

- [ ] Create `KrythLogoAnimation.tsx`
- [ ] Create `StartupStatus.tsx`
- [ ] Create `KrythSplashScreen.tsx`
- [ ] Integrate splash into `index.react.tsx`
- [ ] Verify reduced motion support with `motion` library

## Phase B — Onboarding State Management

- [ ] Add onboarding state to `krythStore.ts`
- [ ] Create `onboarding.ts` for persistence
- [ ] Implement first-launch detection
- [ ] Implement versioned state management
- [ ] Implement interrupted setup recovery

## Phase C — Welcome and Workspace Setup

- [ ] Create `WelcomeStep.tsx`
- [ ] Create `OnboardingShell.tsx`
- [ ] Create `OnboardingProgress.tsx`
- [ ] Create `WorkspaceStep.tsx`
- [ ] Create `WorkspaceSetup.tsx`
- [ ] Implement recent workspace history

## Phase D — AI Provider Configuration

- [ ] Create `ProviderSetup.tsx`
- [ ] Create `ConnectionStatus.tsx`
- [ ] Create `ProviderStep.tsx`
- [ ] Implement provider list from bridge
- [ ] Implement provider-specific fields
- [ ] Implement API key masking
- [ ] Implement real connection testing

## Phase E — Preferences and Completion

- [ ] Create `PreferencesStep.tsx`
- [ ] Create `ThemeSetup.tsx`
- [ ] Create `SummaryCard.tsx`
- [ ] Create `CompletionStep.tsx`
- [ ] Implement finish behavior
- [ ] Implement transition to main app

## Phase F — Returning-User Experience

- [ ] Verify fast startup path
- [ ] Verify workspace restoration
- [ ] Verify missing workspace recovery
- [ ] Verify invalid configuration recovery

## Testing

- [ ] Unit tests for all components
- [ ] Integration tests for onboarding flow
- [ ] Manual verification checklist
- [ ] TypeScript type check
- [ ] Production build

## Final Verification

- [ ] Launch on Windows desktop
- [ ] Verify first-launch experience
- [ ] Verify returning-user experience
- [ ] Verify all error recovery paths