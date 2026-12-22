use std::path::PathBuf;

/// Embed `kryth.manifest` into **every** link target of this package.
///
/// The manifest declares the ComCtl32 v6 dependency. Without it the loader
/// resolves `comctl32.dll` to the System32 v5.82 copy, which does not export
/// `TaskDialogIndirect` (imported by `muda`, `rfd` and `tauri-runtime-wry`),
/// and the process dies with `STATUS_ENTRYPOINT_NOT_FOUND` (0xC0000139) before
/// `main` runs. That is exactly what happened to `cargo test --lib`: the test
/// harness is not a `bin`, so it never received the manifest `tauri_build`
/// embeds.
///
/// Supplying it here instead of through `tauri_build` is what makes the
/// directive apply uniformly:
///
/// * `cargo:rustc-link-arg-bins` (what `embed-resource` uses) reaches only
///   binaries, so the `--lib` harness stayed manifest-less.
/// * `cargo:rustc-link-arg-tests` reaches only `[[test]]` targets, not the
///   `--lib` harness, and cargo rejects it for a package without a `tests/`
///   directory.
/// * `cargo:rustc-link-arg` reaches all of them — but a second manifest next
///   to the one `tauri_build` puts in `resource.lib` fails the link with
///   LNK1123 (duplicate MANIFEST resource).
///
/// So `tauri_build` is asked to build the resources *without* its app
/// manifest (`Attributes::new_without_app_manifest`), leaving the icon and
/// version info in `resource.lib`, and this file becomes the single manifest
/// for the binary, the unit-test harness and integration tests alike. Its
/// contents are deliberately identical to tauri's default app manifest.
fn embed_app_manifest() {
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") {
        return;
    }

    let manifest = PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").expect("CARGO_MANIFEST_DIR"))
        .join("kryth.manifest");
    // Tracked source file, so watching it is safe (an `OUT_DIR` file would
    // loop the build, since it is rewritten on every build-script run).
    println!("cargo:rerun-if-changed={}", manifest.display());
    println!("cargo:rustc-link-arg=/MANIFEST:EMBED");
    println!("cargo:rustc-link-arg=/MANIFESTINPUT:{}", manifest.display());
}

fn main() {
    println!("cargo:rerun-if-changed=binaries/kryth-bridge-x86_64-pc-windows-msvc.exe");
    let attributes = tauri_build::Attributes::new()
        .windows_attributes(tauri_build::WindowsAttributes::new_without_app_manifest());
    if let Err(error) = tauri_build::try_build(attributes) {
        panic!("tauri_build failed: {error}");
    }
    embed_app_manifest();
}
