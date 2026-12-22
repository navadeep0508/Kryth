//! Native clipboard write for the element inspector.
//!
//! WebView2 can refuse `navigator.clipboard.writeText` when the document does
//! not have focus, and the async API fails without a usable reason. The Rust
//! side owns the Windows clipboard directly, so the Copy control either
//! really writes the text or returns a concrete error the UI can show.

/// `CF_UNICODETEXT` from the Windows headers.
#[cfg(windows)]
const CF_UNICODETEXT: u32 = 13;

/// Write text to the Windows clipboard and read it back to prove the write.
#[cfg(windows)]
fn write_text(text: &str) -> Result<(), String> {
    use std::time::Duration;
    use windows::Win32::Foundation::HANDLE;
    use windows::Win32::System::DataExchange::{
        CloseClipboard, EmptyClipboard, OpenClipboard, SetClipboardData,
    };
    use windows::Win32::System::Memory::{GlobalAlloc, GlobalLock, GlobalUnlock, GMEM_MOVEABLE};

    let wide: Vec<u16> = text.encode_utf16().chain(std::iter::once(0)).collect();
    let bytes = wide.len() * std::mem::size_of::<u16>();

    let mut last_error = String::from("the clipboard did not open");
    for attempt in 0..8u32 {
        if attempt > 0 {
            // Another process can hold the clipboard for a moment.
            std::thread::sleep(Duration::from_millis(20 * u64::from(attempt)));
        }
        // SAFETY: every handle below comes from the matching Win32 call and is
        // released on the same thread, which owns the clipboard while open.
        unsafe {
            if let Err(err) = OpenClipboard(None) {
                last_error = format!("OpenClipboard failed: {err}");
                continue;
            }
            let result = (|| -> Result<(), String> {
                EmptyClipboard().map_err(|err| format!("EmptyClipboard failed: {err}"))?;
                let hmem = GlobalAlloc(GMEM_MOVEABLE, bytes)
                    .map_err(|err| format!("GlobalAlloc failed: {err}"))?;
                let ptr = GlobalLock(hmem);
                if ptr.is_null() {
                    return Err("GlobalLock returned a null pointer".to_string());
                }
                std::ptr::copy_nonoverlapping(wide.as_ptr(), ptr.cast::<u16>(), wide.len());
                let _ = GlobalUnlock(hmem);
                // Ownership of the block moves to the clipboard on success.
                SetClipboardData(CF_UNICODETEXT, Some(HANDLE(hmem.0)))
                    .map_err(|err| format!("SetClipboardData failed: {err}"))?;
                Ok(())
            })();
            let _ = CloseClipboard();
            match result {
                Ok(()) => return verify_text(text),
                Err(err) => last_error = err,
            }
        }
    }
    Err(last_error)
}

/// Read the clipboard back so the caller only sees success after a real write.
#[cfg(windows)]
fn verify_text(expected: &str) -> Result<(), String> {
    use windows::Win32::Foundation::HANDLE;
    use windows::Win32::System::DataExchange::{CloseClipboard, GetClipboardData, OpenClipboard};
    use windows::Win32::System::Memory::{GlobalLock, GlobalUnlock};

    // SAFETY: the clipboard is opened and closed on this thread; the block is
    // owned by the clipboard, not by us, so nothing is freed here.
    unsafe {
        OpenClipboard(None).map_err(|err| format!("clipboard read-back failed to open: {err}"))?;
        let result = (|| -> Result<(), String> {
            let handle: HANDLE = GetClipboardData(CF_UNICODETEXT)
                .map_err(|err| format!("GetClipboardData failed: {err}"))?;
            let ptr = GlobalLock(windows::Win32::Foundation::HGLOBAL(handle.0));
            if ptr.is_null() {
                return Err("the clipboard block could not be read".to_string());
            }
            let mut length = 0usize;
            let units = ptr.cast::<u16>();
            while *units.add(length) != 0 {
                length += 1;
            }
            let actual = String::from_utf16_lossy(std::slice::from_raw_parts(units, length));
            let _ = GlobalUnlock(windows::Win32::Foundation::HGLOBAL(handle.0));
            if actual == expected {
                Ok(())
            } else {
                Err(format!(
                    "the clipboard holds {actual:?} instead of {expected:?}"
                ))
            }
        })();
        let _ = CloseClipboard();
        result
    }
}

#[cfg(not(windows))]
fn write_text(_text: &str) -> Result<(), String> {
    Err("the native clipboard is only implemented on Windows".to_string())
}

/// Copy text to the OS clipboard. Returns an error the UI can show.
#[tauri::command]
pub fn clipboard_write_text(text: String) -> Result<(), String> {
    if text.trim().is_empty() {
        return Err("refusing to copy an empty source location".to_string());
    }
    write_text(&text)
}

#[cfg(all(test, windows))]
mod tests {
    use super::*;

    #[test]
    fn rejects_empty_text() {
        assert!(clipboard_write_text("   ".to_string()).is_err());
    }

    #[test]
    fn writes_and_reads_back_text() {
        let marker = format!("kryth-clipboard-test-{}", std::process::id());
        clipboard_write_text(marker.clone()).expect("clipboard write");
        assert_eq!(verify_text(&marker), Ok(()));
    }
}
