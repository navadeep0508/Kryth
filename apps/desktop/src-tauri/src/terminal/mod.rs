use std::collections::HashMap;
use std::io::{Read, Write};
#[cfg(not(windows))]
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use tauri::{AppHandle, Emitter, Runtime};

#[cfg(windows)]
use std::os::windows::io::FromRawHandle;

#[cfg(windows)]
use windows::core::PCWSTR;
#[cfg(windows)]
use windows::Win32::Foundation::{CloseHandle, HANDLE};
#[cfg(windows)]
use windows::Win32::Security::SECURITY_ATTRIBUTES;
#[cfg(windows)]
use windows::Win32::System::Console::{
    ClosePseudoConsole, CreatePseudoConsole, ResizePseudoConsole, SetConsoleCtrlHandler, COORD,
    HPCON,
};
#[cfg(windows)]
use windows::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
    SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};
#[cfg(windows)]
use windows::Win32::System::Pipes::CreatePipe;
#[cfg(windows)]
use windows::Win32::System::Threading::{
    CreateProcessW, DeleteProcThreadAttributeList, GetExitCodeProcess,
    InitializeProcThreadAttributeList, OpenProcess, TerminateProcess, UpdateProcThreadAttribute,
    WaitForSingleObject, EXTENDED_STARTUPINFO_PRESENT, INFINITE, PROCESS_ACCESS_RIGHTS,
    PROCESS_INFORMATION, PROCESS_QUERY_LIMITED_INFORMATION, STARTF_USESTDHANDLES, STARTUPINFOEXW,
    STARTUPINFOW,
};

#[cfg(windows)]
const PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE: usize = 0x00020016;

#[derive(Clone, serde::Serialize)]
pub struct TerminalOutputPayload {
    pub id: String,
    pub data: String,
}

#[derive(Clone, serde::Serialize)]
pub struct TerminalExitPayload {
    pub id: String,
}

#[derive(Default)]
pub struct TerminalManager {
    sessions: Arc<Mutex<HashMap<String, PtySession>>>,
}

struct PtySession {
    cwd: String,
    #[cfg(windows)]
    process_info: PROCESS_INFORMATION,
    #[cfg(windows)]
    hpc: HPCON,
    #[cfg(windows)]
    input: Option<std::fs::File>,
    #[cfg(windows)]
    job: Option<HANDLE>,
    #[cfg(not(windows))]
    child: Child,
    #[cfg(not(windows))]
    stdin: Option<std::process::ChildStdin>,
}

#[cfg(windows)]
unsafe impl Send for PtySession {}
#[cfg(windows)]
unsafe impl Sync for PtySession {}

#[cfg(windows)]
fn build_environment_block(env_vars: &[(String, String)], extra_path: &[String]) -> Vec<u16> {
    use std::collections::{BTreeMap, HashSet};
    use std::ffi::OsString;
    use std::os::windows::ffi::OsStrExt;

    let mut map: BTreeMap<String, (OsString, OsString)> = BTreeMap::new();
    for (key, value) in std::env::vars_os() {
        map.insert(key.to_string_lossy().to_uppercase(), (key, value));
    }

    // Merge runtime bin paths into PATH, preserving existing entries and
    // dropping duplicates/malformed entries.
    let current_path = map
        .get("PATH")
        .map(|(_, value)| value.clone())
        .unwrap_or_default();
    let mut parts: Vec<std::path::PathBuf> = Vec::new();
    let mut seen: HashSet<String> = HashSet::new();
    for path in extra_path
        .iter()
        .map(std::path::PathBuf::from)
        .chain(std::env::split_paths(&current_path))
    {
        if path.as_os_str().is_empty() {
            continue;
        }
        let key = path.to_string_lossy().to_lowercase();
        if seen.insert(key) {
            parts.push(path);
        }
    }
    if let Ok(joined) = std::env::join_paths(parts) {
        map.insert("PATH".to_string(), (OsString::from("PATH"), joined));
    }

    for (key, value) in env_vars {
        map.insert(
            key.to_uppercase(),
            (OsString::from(key), OsString::from(value)),
        );
    }

    let mut block: Vec<u16> = Vec::new();
    for (_, (key, value)) in map {
        block.extend(key.as_os_str().encode_wide());
        block.push('=' as u16);
        block.extend(value.as_os_str().encode_wide());
        block.push(0);
    }
    block.push(0);
    block
}

/// Validate a terminal session id supplied from the (untrusted) frontend boundary.
pub fn validate_terminal_id(raw: &str) -> Result<(), String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Err("Terminal id cannot be empty.".to_string());
    }
    if trimmed.len() > 64 {
        return Err("Terminal id is too long.".to_string());
    }
    if !trimmed
        .chars()
        .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_' || c == '.')
    {
        return Err("Terminal id contains invalid characters.".to_string());
    }
    Ok(())
}

/// Validate an optional shell selection.
pub fn validate_shell(raw: Option<&str>) -> Result<(), String> {
    match raw {
        None => Ok(()),
        Some(s) => {
            let t = s.trim();
            if t.is_empty() {
                return Ok(());
            }
            let lower = t.to_lowercase();
            match lower.as_str() {
                "powershell" | "powershell.exe" | "cmd" | "cmd.exe" | "bash" | "sh" | "zsh" => {
                    Ok(())
                }
                _ => Err(format!("Unsupported shell '{t}'.")),
            }
        }
    }
}

impl TerminalManager {
    pub fn spawn<R: Runtime>(
        &self,
        app: &AppHandle<R>,
        id: String,
        cwd: String,
        env_vars: Vec<(String, String)>,
        extra_path: Vec<String>,
        shell: Option<String>,
    ) -> Result<String, String> {
        validate_terminal_id(&id)?;
        validate_shell(shell.as_deref())?;
        let clean_cwd = cwd.strip_prefix(r"\\?\").unwrap_or(&cwd).to_string();
        let cwd_path = std::path::Path::new(&clean_cwd);
        if !cwd_path.is_dir() {
            return Err(format!(
                "Terminal working directory does not exist: {clean_cwd}"
            ));
        }
        // Reattaching a UI to an existing session keeps it if cwd still matches;
        // if workspace changed, terminate the stale PTY and respawn in the new cwd.
        let same_cwd = self
            .sessions
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .get(&id)
            .map(|s| s.cwd.eq_ignore_ascii_case(&clean_cwd));
        match same_cwd {
            Some(true) => return Ok(id),
            Some(false) => {
                let _ = self.kill(&id);
            }
            None => {}
        }
        #[cfg(windows)]
        {
            self.spawn_conpty(app, id, clean_cwd, env_vars, extra_path, shell)
        }
        #[cfg(not(windows))]
        {
            self.spawn_pipe(app, id, clean_cwd)
        }
    }

    #[cfg(windows)]
    fn spawn_conpty<R: Runtime>(
        &self,
        app: &AppHandle<R>,
        id: String,
        cwd: String,
        env_vars: Vec<(String, String)>,
        extra_path: Vec<String>,
        shell: Option<String>,
    ) -> Result<String, String> {
        use std::ffi::OsStr;
        use std::os::windows::ffi::OsStrExt;

        // Create pipes for PTY I/O. Handles must be inheritable for the
        // pseudoconsole/conhost side.
        let sa = SECURITY_ATTRIBUTES {
            nLength: std::mem::size_of::<SECURITY_ATTRIBUTES>() as u32,
            lpSecurityDescriptor: std::ptr::null_mut(),
            bInheritHandle: windows::core::BOOL(1),
        };
        let mut h_pty_in_read: HANDLE = HANDLE::default();
        let mut h_pipe_in_write: HANDLE = HANDLE::default();
        unsafe {
            CreatePipe(&mut h_pty_in_read, &mut h_pipe_in_write, Some(&sa), 0)
                .map_err(|e| format!("CreatePipe input failed: {e}"))?;
        }
        let mut h_pipe_out_read: HANDLE = HANDLE::default();
        let mut h_pty_out_write: HANDLE = HANDLE::default();
        unsafe {
            CreatePipe(&mut h_pipe_out_read, &mut h_pty_out_write, Some(&sa), 0)
                .map_err(|e| format!("CreatePipe output failed: {e}"))?;
        }

        let size = COORD { X: 120, Y: 30 };
        let hpc = match unsafe { CreatePseudoConsole(size, h_pty_in_read, h_pty_out_write, 0) } {
            Ok(hpc) => hpc,
            Err(e) => {
                unsafe {
                    let _ = CloseHandle(h_pty_in_read);
                    let _ = CloseHandle(h_pty_out_write);
                    let _ = CloseHandle(h_pipe_in_write);
                    let _ = CloseHandle(h_pipe_out_read);
                }
                return Err(format!("CreatePseudoConsole failed: {e}"));
            }
        };

        // Let ConPTY translate ETX (0x03) into CTRL_C_EVENT for the child
        // instead of the host process consuming it.
        unsafe {
            let _ = SetConsoleCtrlHandler(None, false);
        }

        // Build attribute list.
        let mut attr_size: usize = 0;
        unsafe {
            let _ = InitializeProcThreadAttributeList(None, 1, Some(0), &mut attr_size);
        }
        let mut attr_buf = vec![0u8; attr_size];
        let attr_list = windows::Win32::System::Threading::LPPROC_THREAD_ATTRIBUTE_LIST(
            attr_buf.as_mut_ptr() as *mut std::ffi::c_void,
        );
        unsafe {
            InitializeProcThreadAttributeList(Some(attr_list), 1, Some(0), &mut attr_size)
                .map_err(|e| format!("InitializeProcThreadAttributeList failed: {e}"))?;
            UpdateProcThreadAttribute(
                attr_list,
                0,
                PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE,
                Some(hpc.0 as *const std::ffi::c_void),
                std::mem::size_of::<HPCON>(),
                None,
                None,
            )
            .map_err(|e| format!("UpdateProcThreadAttribute failed: {e}"))?;
        }

        // Command line. Default to PowerShell; allow CMD explicitly.
        let command = match shell.as_deref() {
            Some("cmd") | Some("cmd.exe") => "cmd.exe",
            _ => "powershell.exe -NoLogo",
        };
        let mut cmd_line: Vec<u16> = OsStr::new(command)
            .encode_wide()
            .chain(std::iter::once(0))
            .collect();

        // Startup directory.
        let cwd_wide: Vec<u16> = OsStr::new(&cwd)
            .encode_wide()
            .chain(std::iter::once(0))
            .collect();

        let si = STARTUPINFOEXW {
            StartupInfo: STARTUPINFOW {
                cb: std::mem::size_of::<STARTUPINFOEXW>() as u32,
                dwFlags: STARTF_USESTDHANDLES,
                ..Default::default()
            },
            lpAttributeList: attr_list,
        };
        let mut pi = PROCESS_INFORMATION::default();
        let env_block = build_environment_block(&env_vars, &extra_path);

        let created = unsafe {
            CreateProcessW(
                None,
                Some(windows::core::PWSTR(cmd_line.as_mut_ptr())),
                None,
                None,
                false,
                EXTENDED_STARTUPINFO_PRESENT
                    | windows::Win32::System::Threading::CREATE_UNICODE_ENVIRONMENT,
                Some(env_block.as_ptr() as *const std::ffi::c_void),
                PCWSTR(cwd_wide.as_ptr()),
                &si.StartupInfo,
                &mut pi,
            )
        };
        unsafe {
            DeleteProcThreadAttributeList(attr_list);
            // The pseudoconsole owns its duplicated ends. Close the parent copies
            // so output reaches EOF when the shell exits.
            let _ = CloseHandle(h_pty_in_read);
            let _ = CloseHandle(h_pty_out_write);
        }
        if let Err(e) = created {
            unsafe {
                ClosePseudoConsole(hpc);
                let _ = CloseHandle(h_pipe_in_write);
                let _ = CloseHandle(h_pipe_out_read);
            }
            return Err(format!("CreateProcessW failed: {e}"));
        }

        let mut immediate_exit: u32 = 0;
        unsafe {
            let _ = GetExitCodeProcess(pi.hProcess, &mut immediate_exit);
        }
        tracing::debug!(
            pid = pi.dwProcessId,
            exit_code = immediate_exit,
            "ConPTY shell created"
        );
        let waiter_pid = pi.dwProcessId;
        let waiter_app = app.clone();
        let waiter_id = id.clone();
        std::thread::spawn(move || unsafe {
            if let Ok(handle) = OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_ACCESS_RIGHTS(0x00100000),
                false,
                waiter_pid,
            ) {
                WaitForSingleObject(handle, INFINITE);
                let mut code: u32 = 0;
                let _ = GetExitCodeProcess(handle, &mut code);
                tracing::debug!(pid = waiter_pid, exit_code = code, "ConPTY shell exited");
                let _ = waiter_app.emit("terminal:exit", TerminalExitPayload { id: waiter_id });
                let _ = CloseHandle(handle);
            }
        });

        // Job object for process-tree cleanup.
        let job = unsafe { CreateJobObjectW(None, None).ok() };
        if let Some(job) = job {
            let mut info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            unsafe {
                let _ = SetInformationJobObject(
                    job,
                    JobObjectExtendedLimitInformation,
                    &info as *const _ as *const _,
                    std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                );
                let _ = AssignProcessToJobObject(job, pi.hProcess);
            }
        }

        // Convert input write handle to File.
        let input_file = unsafe { std::fs::File::from_raw_handle(h_pipe_in_write.0 as *mut _) };

        // Reader thread for output.
        let app_clone = app.clone();
        let id_clone = id.clone();
        let h_out = h_pipe_out_read.0 as usize;
        std::thread::spawn(move || {
            let h = HANDLE(h_out as *mut _);
            let mut file = unsafe { std::fs::File::from_raw_handle(h.0 as *mut _) };
            let mut buf = [0u8; 4096];
            loop {
                match file.read(&mut buf) {
                    Ok(0) => break,
                    Ok(n) => {
                        let text = String::from_utf8_lossy(&buf[..n]).to_string();
                        let _ = app_clone.emit(
                            "terminal:output",
                            TerminalOutputPayload {
                                id: id_clone.clone(),
                                data: text,
                            },
                        );
                    }
                    Err(_) => break,
                }
            }
            let _ = app_clone.emit("terminal:exit", TerminalExitPayload { id: id_clone });
        });

        let session = PtySession {
            cwd,
            process_info: pi,
            hpc,
            input: Some(input_file),
            job,
        };
        self.sessions
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .insert(id.clone(), session);
        Ok(id)
    }

    #[cfg(not(windows))]
    fn spawn_pipe<R: Runtime>(
        &self,
        app: &AppHandle<R>,
        id: String,
        cwd: String,
    ) -> Result<String, String> {
        let mut cmd = Command::new("bash");
        cmd.args(["-l"])
            .current_dir(&cwd)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        let mut child = cmd.spawn().map_err(|e| e.to_string())?;
        let stdin = child.stdin.take();
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| "Failed to capture child stdout".to_string())?;
        let app_clone = app.clone();
        let id_clone = id.clone();
        std::thread::spawn(move || {
            let mut buf = [0u8; 4096];
            let mut reader = stdout;
            loop {
                match reader.read(&mut buf) {
                    Ok(0) => break,
                    Ok(n) => {
                        let text = String::from_utf8_lossy(&buf[..n]).to_string();
                        let _ = app_clone.emit(
                            "terminal:output",
                            TerminalOutputPayload {
                                id: id_clone.clone(),
                                data: text,
                            },
                        );
                    }
                    Err(_) => break,
                }
            }
            let _ = app_clone.emit("terminal:exit", TerminalExitPayload { id: id_clone });
        });
        let session = PtySession { cwd, child, stdin };
        self.sessions
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .insert(id.clone(), session);
        Ok(id)
    }

    pub fn write(&self, id: &str, data: &str) -> Result<(), String> {
        validate_terminal_id(id)?;
        if data.len() > 65536 {
            return Err("Terminal write payload is too large.".to_string());
        }
        let mut sessions = self.sessions.lock().unwrap_or_else(|e| e.into_inner());
        let session = sessions.get_mut(id).ok_or("Terminal session not found")?;
        #[cfg(windows)]
        {
            if let Some(input) = &mut session.input {
                input
                    .write_all(data.as_bytes())
                    .map_err(|e| e.to_string())?;
                input.flush().map_err(|e| e.to_string())?;
            }
        }
        #[cfg(not(windows))]
        {
            if let Some(stdin) = &mut session.stdin {
                stdin
                    .write_all(data.as_bytes())
                    .map_err(|e| e.to_string())?;
                stdin.flush().map_err(|e| e.to_string())?;
            }
        }
        Ok(())
    }

    pub fn resize(&self, id: &str, cols: u16, rows: u16) -> Result<(), String> {
        validate_terminal_id(id)?;
        if cols == 0 || cols > 500 || rows == 0 || rows > 200 {
            return Err("Terminal dimensions out of range.".to_string());
        }
        #[cfg(windows)]
        {
            let sessions = self.sessions.lock().unwrap_or_else(|e| e.into_inner());
            let session = sessions.get(id).ok_or("Terminal session not found")?;
            unsafe {
                ResizePseudoConsole(
                    session.hpc,
                    COORD {
                        X: cols as i16,
                        Y: rows as i16,
                    },
                )
                .map_err(|e| e.to_string())?;
            }
            Ok(())
        }
        #[cfg(not(windows))]
        {
            let _ = (id, cols, rows);
            Ok(())
        }
    }

    pub fn kill(&self, id: &str) -> Result<(), String> {
        validate_terminal_id(id)?;
        let mut sessions = self.sessions.lock().unwrap_or_else(|e| e.into_inner());
        if let Some(session) = sessions.remove(id) {
            #[cfg(windows)]
            {
                unsafe {
                    let _ = TerminateProcess(session.process_info.hProcess, 1);
                    let _ = CloseHandle(session.process_info.hThread);
                    let _ = CloseHandle(session.process_info.hProcess);
                    ClosePseudoConsole(session.hpc);
                    if let Some(job) = session.job {
                        let _ = CloseHandle(job);
                    }
                }
            }
            #[cfg(not(windows))]
            {
                let mut child = session.child;
                let _ = child.kill();
            }
        }
        Ok(())
    }

    pub fn kill_all(&self) {
        let ids: Vec<String> = self
            .sessions
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .keys()
            .cloned()
            .collect();
        for id in ids {
            let _ = self.kill(&id);
        }
    }
}

#[cfg(test)]
mod boundary_tests {
    use super::*;

    #[test]
    fn terminal_id_validation() {
        assert!(validate_terminal_id("main-terminal").is_ok());
        assert!(validate_terminal_id("").is_err());
        assert!(validate_terminal_id("bad id").is_err());
        assert!(validate_terminal_id(&"a".repeat(65)).is_err());
    }

    #[test]
    fn shell_validation() {
        assert!(validate_shell(None).is_ok());
        assert!(validate_shell(Some("powershell")).is_ok());
        assert!(validate_shell(Some("bash")).is_ok());
        assert!(validate_shell(Some("evil.exe")).is_err());
    }
}

#[cfg(all(test, windows))]
mod env_tests {
    #[test]
    fn environment_block_includes_unicode_and_dedupes_path() {
        let block = super::build_environment_block(
            &[("KRYTH_UNICODE".to_string(), "café".to_string())],
            &["C:/kryth/bin".to_string(), "C:/KRYTH/BIN".to_string()],
        );
        let text = String::from_utf16_lossy(&block);
        assert!(text.contains("KRYTH_UNICODE=café"));
        let count = text.matches("C:/kryth/bin").count() + text.matches("C:/KRYTH/BIN").count();
        assert_eq!(count, 1, "PATH entry should appear once: {text}");
        assert!(
            block.ends_with(&[0, 0]),
            "block must be double-null terminated"
        );
    }
}
