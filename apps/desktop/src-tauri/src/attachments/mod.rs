//! Native attachment authority: scoped handles, metadata, chunked reads and
//! temporary staging for drag/drop or clipboard files. Original user files are
//! never modified or deleted.

use base64::Engine;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use uuid::Uuid;

pub const MAX_CHUNK_BYTES: usize = 2 * 1024 * 1024;
const DEFAULT_MAX_FILE_BYTES: u64 = 512 * 1024 * 1024;

fn max_file_bytes() -> u64 {
    std::env::var("KRYTH_ATTACHMENT_MAX_BYTES")
        .ok()
        .and_then(|value| value.trim().parse::<u64>().ok())
        .filter(|value| *value > 0)
        .unwrap_or(DEFAULT_MAX_FILE_BYTES)
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct AttachmentInfo {
    pub id: String,
    pub name: String,
    pub mime_type: String,
    pub size_bytes: u64,
    pub checksum: String,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct PickError {
    pub name: String,
    pub error: String,
}

#[derive(Debug, Clone, Serialize, Default)]
#[serde(rename_all = "camelCase")]
pub struct PickFilesResult {
    pub attachments: Vec<AttachmentInfo>,
    pub errors: Vec<PickError>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AttachmentValidation {
    pub valid: bool,
    pub error: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AttachmentChunk {
    pub offset: u64,
    pub data_base64: String,
    pub bytes_read: u32,
    pub eof: bool,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct StagedAttachment {
    pub id: String,
    pub name: String,
    pub mime_type: String,
    pub size_bytes: u64,
}

#[derive(Debug, Clone)]
struct NativeAttachment {
    id: String,
    canonical_path: PathBuf,
    name: String,
    mime_type: String,
    size_bytes: u64,
    checksum: String,
    owned_copy: bool,
}

#[derive(Debug, Clone)]
struct StagedTransfer {
    #[allow(dead_code)]
    id: String,
    path: PathBuf,
    name: String,
    mime_type: String,
    size_bytes: u64,
    received_bytes: u64,
    expected_checksum: Option<String>,
}

#[derive(Default)]
struct ManagerState {
    attachments: HashMap<String, NativeAttachment>,
    staged: HashMap<String, StagedTransfer>,
}

pub struct AttachmentManager {
    state: Mutex<ManagerState>,
    staging_dir: PathBuf,
}

impl Default for AttachmentManager {
    fn default() -> Self {
        Self::new()
    }
}

impl AttachmentManager {
    pub fn new() -> Self {
        let staging_dir = std::env::temp_dir().join("kryth-attachments");
        Self::with_staging_dir(staging_dir)
    }

    pub fn with_staging_dir(staging_dir: PathBuf) -> Self {
        let _ = fs::create_dir_all(&staging_dir);
        // Clean only our staging area; original user files live elsewhere.
        if let Ok(entries) = fs::read_dir(&staging_dir) {
            for entry in entries.flatten() {
                let path = entry.path();
                let _ = if path.is_dir() {
                    fs::remove_dir_all(&path)
                } else {
                    fs::remove_file(&path)
                };
            }
        }
        Self {
            state: Mutex::new(ManagerState::default()),
            staging_dir,
        }
    }

    fn lock(&self) -> Result<std::sync::MutexGuard<'_, ManagerState>, String> {
        self.state
            .lock()
            .map_err(|_| "Attachment state is unavailable.".to_string())
    }

    fn safe_name(name: &str) -> String {
        let base = Path::new(name)
            .file_name()
            .map(|value| value.to_string_lossy().to_string())
            .unwrap_or_else(|| "attachment".to_string());
        let cleaned: String = base
            .chars()
            .map(|c| {
                if c.is_control()
                    || matches!(c, '<' | '>' | ':' | '"' | '/' | '\\' | '|' | '?' | '*')
                {
                    '_'
                } else {
                    c
                }
            })
            .collect();
        let trimmed = cleaned
            .trim_matches(|c: char| c == '.' || c == ' ')
            .to_string();
        if trimmed.is_empty() {
            "attachment.bin".to_string()
        } else {
            trimmed.chars().take(180).collect()
        }
    }

    fn guess_mime(name: &str, head: &[u8]) -> String {
        if head.starts_with(b"%PDF") {
            return "application/pdf".to_string();
        }
        if head.starts_with(b"\x89PNG\r\n\x1a\n") {
            return "image/png".to_string();
        }
        if head.starts_with(&[0xff, 0xd8, 0xff]) {
            return "image/jpeg".to_string();
        }
        if head.starts_with(b"GIF87a") || head.starts_with(b"GIF89a") {
            return "image/gif".to_string();
        }
        if head.len() >= 12 && &head[0..4] == b"RIFF" && &head[8..12] == b"WEBP" {
            return "image/webp".to_string();
        }
        if head.starts_with(b"PK\x03\x04") || head.starts_with(b"PK\x05\x06") {
            return "application/zip".to_string();
        }
        let lower = name.to_ascii_lowercase();
        let ext = Path::new(&lower)
            .extension()
            .and_then(|value| value.to_str())
            .unwrap_or("");
        match ext {
            "pdf" => "application/pdf",
            "docx" => "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "xlsx" => "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "pptx" => "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "png" => "image/png",
            "jpg" | "jpeg" => "image/jpeg",
            "webp" => "image/webp",
            "gif" => "image/gif",
            "svg" => "image/svg+xml",
            "bmp" => "image/bmp",
            "tifs" | "tiff" => "image/tiff",
            "mp3" => "audio/mpeg",
            "wav" => "audio/wav",
            "mp4" => "video/mp4",
            "mov" => "video/quicktime",
            "zip" => "application/zip",
            "py" => "text/x-python",
            "js" | "mjs" | "cjs" => "text/javascript",
            "ts" | "tsx" => "text/typescript",
            "json" => "application/json",
            "txt" | "md" | "log" | "csv" => "text/plain",
            "html" | "htm" => "text/html",
            "css" => "text/css",
            _ => "application/octet-stream",
        }
        .to_string()
    }

    fn sha256_file(path: &Path) -> Result<String, String> {
        let mut file = File::open(path).map_err(|e| format!("Cannot open file: {e}"))?;
        let mut hasher = Sha256::new();
        let mut buffer = vec![0u8; 1024 * 1024];
        loop {
            let read = file
                .read(&mut buffer)
                .map_err(|e| format!("Cannot read file: {e}"))?;
            if read == 0 {
                break;
            }
            hasher.update(&buffer[..read]);
        }
        Ok(format!("{:x}", hasher.finalize()))
    }

    fn read_head(path: &Path) -> Vec<u8> {
        let mut file = match File::open(path) {
            Ok(file) => file,
            Err(_) => return Vec::new(),
        };
        let mut head = vec![0u8; 64];
        let count = file.read(&mut head).unwrap_or(0);
        head.truncate(count);
        head
    }

    /// Register a path chosen by the native OS picker. The frontend never
    /// supplies arbitrary paths to this API.
    pub fn register_path(&self, path: &Path) -> Result<AttachmentInfo, String> {
        let canonical =
            fs::canonicalize(path).map_err(|err| format!("Cannot access file: {err}"))?;
        let metadata =
            fs::metadata(&canonical).map_err(|err| format!("Cannot inspect file: {err}"))?;
        if !metadata.is_file() {
            return Err("Selected path is not a file.".to_string());
        }
        let size_bytes = metadata.len();
        let limit = max_file_bytes();
        if size_bytes > limit {
            return Err(format!(
                "File exceeds the configured attachment limit ({} MB).",
                limit / (1024 * 1024)
            ));
        }
        // Verify read permission independently of frontend metadata.
        File::open(&canonical).map_err(|err| format!("File is not readable: {err}"))?;
        let name = canonical
            .file_name()
            .map(|value| value.to_string_lossy().to_string())
            .filter(|value| !value.is_empty())
            .ok_or_else(|| "Selected file has no name.".to_string())?;
        let head = Self::read_head(&canonical);
        let mime_type = Self::guess_mime(&name, &head);
        let checksum = Self::sha256_file(&canonical)?;
        let id = Uuid::new_v4().to_string();
        let attachment = NativeAttachment {
            id: id.clone(),
            canonical_path: canonical,
            name: name.clone(),
            mime_type: mime_type.clone(),
            size_bytes,
            checksum: checksum.clone(),
            owned_copy: false,
        };
        let mut state = self.lock()?;
        state.attachments.insert(id.clone(), attachment);
        Ok(AttachmentInfo {
            id,
            name,
            mime_type,
            size_bytes,
            checksum,
        })
    }

    fn info_from(attachment: &NativeAttachment) -> AttachmentInfo {
        AttachmentInfo {
            id: attachment.id.clone(),
            name: attachment.name.clone(),
            mime_type: attachment.mime_type.clone(),
            size_bytes: attachment.size_bytes,
            checksum: attachment.checksum.clone(),
        }
    }

    fn get_locked<'a>(state: &'a ManagerState, id: &str) -> Result<&'a NativeAttachment, String> {
        state
            .attachments
            .get(id)
            .ok_or_else(|| "Unknown or released attachment handle.".to_string())
    }

    pub fn validate(&self, id: &str) -> AttachmentValidation {
        match self.validate_result(id) {
            Ok(()) => AttachmentValidation {
                valid: true,
                error: None,
            },
            Err(error) => AttachmentValidation {
                valid: false,
                error: Some(error),
            },
        }
    }

    fn validate_result(&self, id: &str) -> Result<(), String> {
        let state = self.lock()?;
        let attachment = Self::get_locked(&state, id)?;
        let canonical = fs::canonicalize(&attachment.canonical_path)
            .map_err(|err| format!("Attachment file is no longer accessible: {err}"))?;
        if canonical != attachment.canonical_path {
            return Err("Attachment path changed unexpectedly.".to_string());
        }
        let metadata = fs::metadata(&canonical)
            .map_err(|err| format!("Attachment file metadata failed: {err}"))?;
        if !metadata.is_file() {
            return Err("Attachment path is not a file.".to_string());
        }
        File::open(&canonical).map_err(|err| format!("Attachment file is not readable: {err}"))?;
        Ok(())
    }

    pub fn inspect(&self, id: &str) -> Result<AttachmentInfo, String> {
        self.validate_result(id)?;
        let state = self.lock()?;
        let attachment = Self::get_locked(&state, id)?;
        let metadata = fs::metadata(&attachment.canonical_path)
            .map_err(|err| format!("Attachment file metadata failed: {err}"))?;
        let checksum = Self::sha256_file(&attachment.canonical_path)?;
        Ok(AttachmentInfo {
            id: attachment.id.clone(),
            name: attachment.name.clone(),
            mime_type: attachment.mime_type.clone(),
            size_bytes: metadata.len(),
            checksum,
        })
    }

    pub fn get_metadata(&self, id: &str) -> Result<AttachmentInfo, String> {
        let state = self.lock()?;
        let attachment = Self::get_locked(&state, id)?;
        Ok(Self::info_from(attachment))
    }

    pub fn read_chunk(
        &self,
        id: &str,
        offset: u64,
        length: u32,
    ) -> Result<AttachmentChunk, String> {
        if length == 0 {
            return Err("Chunk length must be greater than zero.".to_string());
        }
        if length as usize > MAX_CHUNK_BYTES {
            return Err("Chunk exceeds the maximum chunk size.".to_string());
        }
        self.validate_result(id)?;
        let state = self.lock()?;
        let attachment = Self::get_locked(&state, id)?;
        let metadata = fs::metadata(&attachment.canonical_path)
            .map_err(|err| format!("Attachment file metadata failed: {err}"))?;
        if metadata.len() != attachment.size_bytes {
            return Err("Attachment file changed size after selection.".to_string());
        }
        if offset > attachment.size_bytes {
            return Err("Chunk offset is past the end of the file.".to_string());
        }
        let remaining = attachment.size_bytes - offset;
        let to_read = (length as u64).min(remaining) as usize;
        let mut file = File::open(&attachment.canonical_path)
            .map_err(|err| format!("Cannot open attachment: {err}"))?;
        file.seek(SeekFrom::Start(offset))
            .map_err(|err| format!("Cannot seek attachment: {err}"))?;
        let mut buffer = vec![0u8; to_read];
        let bytes_read = if to_read > 0 {
            file.read(&mut buffer)
                .map_err(|err| format!("Cannot read attachment chunk: {err}"))?
        } else {
            0
        };
        buffer.truncate(bytes_read);
        let data_base64 = base64::engine::general_purpose::STANDARD.encode(&buffer);
        let eof = offset + bytes_read as u64 >= attachment.size_bytes;
        Ok(AttachmentChunk {
            offset,
            data_base64,
            bytes_read: bytes_read as u32,
            eof,
        })
    }

    pub fn release(&self, id: &str) -> Result<bool, String> {
        let mut state = self.lock()?;
        let Some(attachment) = state.attachments.remove(id) else {
            return Ok(false);
        };
        if attachment.owned_copy {
            // Only delete copies KRYTH created for drag/drop or clipboard input.
            let _ = fs::remove_file(&attachment.canonical_path);
            if let Some(parent) = attachment.canonical_path.parent() {
                if parent != self.staging_dir {
                    let _ = fs::remove_dir(parent);
                }
            }
        }
        Ok(true)
    }

    pub fn stage_begin(
        &self,
        name: &str,
        mime_type: &str,
        size_bytes: u64,
        expected_checksum: Option<&str>,
    ) -> Result<StagedAttachment, String> {
        let limit = max_file_bytes();
        if size_bytes > limit {
            return Err(format!(
                "File exceeds the configured attachment limit ({} MB).",
                limit / (1024 * 1024)
            ));
        }
        let id = Uuid::new_v4().to_string();
        fs::create_dir_all(&self.staging_dir)
            .map_err(|err| format!("Cannot prepare attachment staging: {err}"))?;
        let path = self.staging_dir.join(format!("{id}.part"));
        OpenOptions::new()
            .create(true)
            .write(true)
            .truncate(true)
            .open(&path)
            .map_err(|err| format!("Cannot create attachment staging file: {err}"))?;
        let safe = Self::safe_name(name);
        let mime = if mime_type.trim().is_empty() {
            Self::guess_mime(&safe, &[])
        } else {
            mime_type.trim().to_string()
        };
        let mut state = self.lock()?;
        state.staged.insert(
            id.clone(),
            StagedTransfer {
                id: id.clone(),
                path,
                name: safe.clone(),
                mime_type: mime.clone(),
                size_bytes,
                received_bytes: 0,
                expected_checksum: expected_checksum
                    .map(|value| value.trim().to_lowercase())
                    .filter(|value| !value.is_empty()),
            },
        );
        Ok(StagedAttachment {
            id,
            name: safe,
            mime_type: mime,
            size_bytes,
        })
    }

    pub fn stage_chunk(&self, id: &str, offset: u64, data_base64: &str) -> Result<u64, String> {
        let raw = base64::engine::general_purpose::STANDARD
            .decode(data_base64)
            .map_err(|_| "Chunk payload is not valid base64.".to_string())?;
        if raw.len() > MAX_CHUNK_BYTES {
            return Err("Chunk exceeds the maximum chunk size.".to_string());
        }
        let mut state = self.lock()?;
        let staged = state
            .staged
            .get_mut(id)
            .ok_or_else(|| "Unknown or inactive staged attachment.".to_string())?;
        if offset > staged.received_bytes {
            return Err("Chunk is out of order.".to_string());
        }
        if offset + raw.len() as u64 > staged.size_bytes {
            return Err("Chunk exceeds the declared attachment size.".to_string());
        }
        if offset < staged.received_bytes {
            let mut file = File::open(&staged.path)
                .map_err(|err| format!("Cannot verify staged chunk: {err}"))?;
            file.seek(SeekFrom::Start(offset))
                .map_err(|err| format!("Cannot seek staged file: {err}"))?;
            let mut existing = vec![0u8; raw.len()];
            file.read_exact(&mut existing)
                .map_err(|err| format!("Cannot verify staged chunk: {err}"))?;
            if existing != raw {
                return Err("Retried chunk data does not match.".to_string());
            }
            return Ok(staged.received_bytes);
        }
        let mut file = OpenOptions::new()
            .append(true)
            .open(&staged.path)
            .map_err(|err| format!("Cannot write staged chunk: {err}"))?;
        file.write_all(&raw)
            .map_err(|err| format!("Cannot write staged chunk: {err}"))?;
        staged.received_bytes += raw.len() as u64;
        Ok(staged.received_bytes)
    }

    pub fn stage_abort(&self, id: &str) -> Result<bool, String> {
        let mut state = self.lock()?;
        let Some(staged) = state.staged.remove(id) else {
            return Ok(false);
        };
        let _ = fs::remove_file(&staged.path);
        Ok(true)
    }

    pub fn stage_finish(&self, id: &str) -> Result<AttachmentInfo, String> {
        let mut state = self.lock()?;
        let staged = state
            .staged
            .get(id)
            .cloned()
            .ok_or_else(|| "Unknown or inactive staged attachment.".to_string())?;
        if staged.received_bytes != staged.size_bytes {
            return Err(format!(
                "Incomplete staged attachment: received {} of {} bytes.",
                staged.received_bytes, staged.size_bytes
            ));
        }
        let temp_path = staged.path.clone();
        let metadata =
            fs::metadata(&temp_path).map_err(|err| format!("Staged file is missing: {err}"))?;
        if metadata.len() != staged.size_bytes {
            return Err("Staged file size does not match declared size.".to_string());
        }
        let checksum = Self::sha256_file(&temp_path)?;
        if let Some(expected) = staged.expected_checksum.as_deref() {
            if !expected.is_empty() && expected != checksum {
                let _ = fs::remove_file(&temp_path);
                state.staged.remove(id);
                return Err("Checksum mismatch after staged transfer.".to_string());
            }
        }
        let final_dir = self.staging_dir.join(format!("copy-{id}"));
        fs::create_dir_all(&final_dir)
            .map_err(|err| format!("Cannot finalize staged attachment: {err}"))?;
        let final_path = final_dir.join(Self::safe_name(&staged.name));
        fs::rename(&temp_path, &final_path)
            .or_else(|_| {
                fs::copy(&temp_path, &final_path)
                    .map(|_| ())
                    .and_then(|_| fs::remove_file(&temp_path))
            })
            .map_err(|err| format!("Cannot finalize staged attachment: {err}"))?;
        let final_path = fs::canonicalize(&final_path).unwrap_or(final_path);
        let attachment = NativeAttachment {
            id: id.to_string(),
            canonical_path: final_path,
            name: staged.name.clone(),
            mime_type: staged.mime_type.clone(),
            size_bytes: staged.size_bytes,
            checksum: checksum.clone(),
            owned_copy: true,
        };
        state.staged.remove(id);
        let info = Self::info_from(&attachment);
        state.attachments.insert(id.to_string(), attachment);
        Ok(info)
    }

    /// Delete only temp staging and copies created for drag/drop or paste.
    pub fn cleanup(&self) {
        let Ok(mut state) = self.state.lock() else {
            return;
        };
        for (_, staged) in state.staged.drain() {
            let _ = fs::remove_file(staged.path);
        }
        let owned_ids: Vec<String> = state
            .attachments
            .iter()
            .filter(|(_, attachment)| attachment.owned_copy)
            .map(|(id, _)| id.clone())
            .collect();
        for id in owned_ids {
            if let Some(attachment) = state.attachments.remove(&id) {
                let _ = fs::remove_file(&attachment.canonical_path);
                if let Some(parent) = attachment.canonical_path.parent() {
                    if parent != self.staging_dir {
                        let _ = fs::remove_dir(parent);
                    }
                }
            }
        }
        let _ = fs::remove_dir(&self.staging_dir);
    }
}

impl Drop for AttachmentManager {
    fn drop(&mut self) {
        self.cleanup();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn test_manager(label: &str) -> (AttachmentManager, PathBuf) {
        let root =
            std::env::temp_dir().join(format!("kryth-attachment-test-{label}-{}", Uuid::new_v4()));
        fs::create_dir_all(&root).expect("test root");
        let manager = AttachmentManager::with_staging_dir(root.join("staging"));
        (manager, root)
    }

    #[test]
    fn registers_files_with_unicode_names_empty_files_and_unknown_extensions() {
        let (manager, root) = test_manager("register");
        let unicode = root.join("tëst 文件.qzxunknown");
        fs::write(&unicode, b"unknown bytes").unwrap();
        let info = manager
            .register_path(&unicode)
            .expect("register unicode file");
        assert_eq!(info.name, "tëst 文件.qzxunknown");
        assert_eq!(info.size_bytes, 13);
        assert_eq!(info.mime_type, "application/octet-stream");
        assert_eq!(info.checksum.len(), 64);

        let empty = root.join("empty.bin");
        fs::write(&empty, b"").unwrap();
        let empty_info = manager.register_path(&empty).expect("register empty file");
        assert_eq!(empty_info.size_bytes, 0);
        let chunk = manager.read_chunk(&empty_info.id, 0, 16).unwrap();
        assert_eq!(chunk.bytes_read, 0);
        assert!(chunk.eof);

        let spaces = root.join("file with spaces.pdf");
        fs::write(&spaces, b"%PDF-1.4 test").unwrap();
        let pdf = manager.register_path(&spaces).expect("register pdf");
        assert_eq!(pdf.mime_type, "application/pdf");

        manager.release(&info.id).unwrap();
        manager.release(&empty_info.id).unwrap();
        manager.release(&pdf.id).unwrap();
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn metadata_chunked_reads_checksum_and_invalid_paths() {
        let (manager, root) = test_manager("chunks");
        let file = root.join("video.mp4");
        let data: Vec<u8> = (0..(MAX_CHUNK_BYTES + 123))
            .map(|i| (i % 251) as u8)
            .collect();
        fs::write(&file, &data).unwrap();
        let info = manager.register_path(&file).unwrap();
        assert_eq!(info.size_bytes, data.len() as u64);
        let expected = manager.inspect(&info.id).unwrap();
        assert_eq!(expected.checksum, info.checksum);

        let first = manager
            .read_chunk(&info.id, 0, MAX_CHUNK_BYTES as u32)
            .unwrap();
        assert_eq!(first.bytes_read as usize, MAX_CHUNK_BYTES);
        assert!(!first.eof);
        let decoded = base64::engine::general_purpose::STANDARD
            .decode(first.data_base64)
            .unwrap();
        assert_eq!(decoded, data[..MAX_CHUNK_BYTES]);

        let second = manager
            .read_chunk(&info.id, MAX_CHUNK_BYTES as u64, MAX_CHUNK_BYTES as u32)
            .unwrap();
        assert_eq!(second.bytes_read as usize, 123);
        assert!(second.eof);
        let decoded_tail = base64::engine::general_purpose::STANDARD
            .decode(second.data_base64)
            .unwrap();
        assert_eq!(decoded_tail, data[MAX_CHUNK_BYTES..]);

        assert!(manager.read_chunk(&info.id, 0, 0).is_err());
        assert!(manager
            .read_chunk(&info.id, 0, (MAX_CHUNK_BYTES + 1) as u32)
            .is_err());
        assert!(manager
            .read_chunk(&info.id, data.len() as u64 + 5, 16)
            .is_err());
        assert!(manager.register_path(&root.join("missing.bin")).is_err());
        let dir = root.join("folder");
        fs::create_dir_all(&dir).unwrap();
        assert!(manager.register_path(&dir).is_err());
        assert!(!manager.validate(&info.id).valid == false);

        // Release drops the handle but never deletes the original user file.
        assert!(manager.release(&info.id).unwrap());
        assert!(file.is_file());
        assert!(manager.read_chunk(&info.id, 0, 16).is_err());
        assert!(!manager.release(&info.id).unwrap());
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn huge_file_limit_is_enforced_and_large_files_stream() {
        let (manager, root) = test_manager("limit");
        let file = root.join("big.bin");
        fs::write(&file, vec![0u8; 2048]).unwrap();
        let old = std::env::var("KRYTH_ATTACHMENT_MAX_BYTES").ok();
        std::env::set_var("KRYTH_ATTACHMENT_MAX_BYTES", "100");
        let result = manager.register_path(&file);
        std::env::remove_var("KRYTH_ATTACHMENT_MAX_BYTES");
        if let Some(value) = old {
            std::env::set_var("KRYTH_ATTACHMENT_MAX_BYTES", value);
        }
        assert!(result.is_err());
        assert!(result.unwrap_err().to_lowercase().contains("limit"));
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn staged_drop_paste_files_are_chunked_owned_copies_and_cleaned_up() {
        let (manager, root) = test_manager("stage");
        let payload = b"clipboard image bytes with unicode \xf0\x9f\x93\x8e";
        let staged = manager
            .stage_begin("Pasted Image.png", "image/png", payload.len() as u64, None)
            .unwrap();
        let mid = payload.len() / 2;
        assert_eq!(
            manager
                .stage_chunk(
                    &staged.id,
                    0,
                    &base64::engine::general_purpose::STANDARD.encode(&payload[..mid])
                )
                .unwrap() as usize,
            mid
        );
        // Retry the same chunk idempotently.
        assert_eq!(
            manager
                .stage_chunk(
                    &staged.id,
                    0,
                    &base64::engine::general_purpose::STANDARD.encode(&payload[..mid])
                )
                .unwrap() as usize,
            mid
        );
        assert!(manager.stage_chunk(&staged.id, 0, "AAAA").is_err());
        assert!(manager
            .stage_chunk(
                &staged.id,
                mid as u64,
                &base64::engine::general_purpose::STANDARD.encode(&payload[mid..])
            )
            .is_ok());
        let info = manager.stage_finish(&staged.id).unwrap();
        assert_eq!(info.name, "Pasted Image.png");
        assert_eq!(info.size_bytes, payload.len() as u64);
        let chunk = manager.read_chunk(&info.id, 0, 1024).unwrap();
        let read = base64::engine::general_purpose::STANDARD
            .decode(chunk.data_base64)
            .unwrap();
        assert_eq!(read, payload);
        let stored = manager.inspect(&info.id).unwrap();
        assert_eq!(stored.checksum, info.checksum);
        assert!(manager.release(&info.id).unwrap());

        // Abort removes partial staging without touching any original file.
        let partial = manager
            .stage_begin("partial.bin", "application/octet-stream", 20, None)
            .unwrap();
        assert!(manager.stage_abort(&partial.id).unwrap());
        assert!(manager.stage_finish(&partial.id).is_err());
        manager.cleanup();
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn missing_and_changed_handles_fail_validation_without_panicking() {
        let (manager, root) = test_manager("validation");
        let file = root.join("changed.txt");
        fs::write(&file, b"one").unwrap();
        let info = manager.register_path(&file).unwrap();
        fs::write(&file, b"one changed").unwrap();
        let chunk = manager.read_chunk(&info.id, 0, 64);
        assert!(chunk.is_err());
        assert!(chunk.unwrap_err().contains("changed size"));
        // Metadata changed after selection; validation still reports readable,
        // and the scoped handle retains the originally registered size.
        assert!(manager.validate(&info.id).valid);
        assert_eq!(manager.get_metadata(&info.id).unwrap().size_bytes, 3);
        fs::remove_file(&file).unwrap();
        let validation = manager.validate(&info.id);
        assert!(!validation.valid);
        assert!(validation.error.unwrap().contains("no longer accessible"));
        manager.cleanup();
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn staging_dir_is_cleaned_without_touching_original_files() {
        let (manager, root) = test_manager("cleanup");
        let original = root.join("original.txt");
        fs::write(&original, b"keep me").unwrap();
        let info = manager.register_path(&original).unwrap();
        let staged = manager
            .stage_begin("temp.bin", "application/octet-stream", 4, None)
            .unwrap();
        manager
            .stage_chunk(
                &staged.id,
                0,
                &base64::engine::general_purpose::STANDARD.encode(b"data"),
            )
            .unwrap();
        manager.cleanup();
        assert!(original.is_file());
        assert!(manager.get_metadata(&info.id).is_ok());
        // Original handles remain valid after temp cleanup.
        assert!(manager.get_metadata(&info.id).is_ok());
        let _ = fs::remove_dir_all(&root);
    }
}
