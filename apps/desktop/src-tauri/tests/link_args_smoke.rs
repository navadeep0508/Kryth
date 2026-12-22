//! Regression guard for the application manifest across target kinds.
//!
//! The desktop library transitively imports `TaskDialogIndirect` from
//! `comctl32.dll` (through `muda`, `rfd` and `tauri-runtime-wry`). That symbol
//! only exists in ComCtl32 **v6**, which the loader activates from an embedded
//! manifest; without one it resolves to the System32 v5.82 copy and the
//! process exits with `STATUS_ENTRYPOINT_NOT_FOUND` (0xC0000139) before `main`
//! runs.
//!
//! Linking this integration test therefore fails to *start* if
//! `build.rs` ever stops applying `kryth.manifest` to non-`bin` targets —
//! which is the exact hole that silently broke `cargo test --lib`.

#[test]
fn desktop_library_links() {
    assert_eq!(std::mem::size_of::<usize>(), 8, "64-bit target");
}
