use std::fs::{self, OpenOptions};
use std::io::Write;
use std::os::windows::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
const DEBUG_LOG_MAX_BYTES: u64 = 200 * 1024;
const WJA_BASE: &str = r"C:\Users\Administrator\Documents\Codex\2026-12-19\wja\outputs\Nova";

static DEBUG_LOG_LOCK: Mutex<()> = Mutex::new(());

/// Appends a non-transcript lifecycle event to `<profile>/scribe-debug.log` (capped at 200 KB).
pub fn debug_log(profile_dir: &Path, msg: &str) {
    let _guard = match DEBUG_LOG_LOCK.lock() {
        Ok(g) => g,
        Err(e) => e.into_inner(),
    };
    let path = profile_dir.join("scribe-debug.log");
    let ts = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| format!("{}.{:03}", d.as_secs(), d.subsec_millis()))
        .unwrap_or_else(|_| "0.000".to_string());
    let truncate = fs::metadata(&path)
        .map(|m| m.len() > DEBUG_LOG_MAX_BYTES)
        .unwrap_or(false);
    let open_res = if truncate {
        OpenOptions::new()
            .create(true)
            .write(true)
            .truncate(true)
            .open(&path)
    } else {
        OpenOptions::new().create(true).append(true).open(&path)
    };
    if let Ok(mut f) = open_res {
        if truncate {
            let _ = writeln!(f, "[{ts}] log rotated (>200KB)");
        }
        let clean = msg.replace(['\r', '\n'], " ");
        let _ = writeln!(f, "[{ts}] {clean}");
    }
}

#[derive(Debug, Clone)]
pub struct AppPaths {
    pub portable: bool,
    pub exe_dir: PathBuf,
    pub app_root: PathBuf,
    pub repo_root: PathBuf,
    pub stage_dir: PathBuf,
    pub profiles_root: PathBuf,
    pub profile_name: String,
    pub profile_dir: PathBuf,
    pub tinyasr_dir: PathBuf,
}

impl AppPaths {
    pub fn resolve(is_test: bool) -> Result<Self, String> {
        let exe_path = std::env::current_exe().map_err(|e| format!("current_exe: {e}"))?;
        let exe_dir = exe_path
            .parent()
            .ok_or_else(|| "missing exe parent".to_string())?
            .to_path_buf();

        let portable_tinyasr = exe_dir.join("runtime").join("tinyasr");
        let manifest_stage = Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .map(Path::to_path_buf)
            .unwrap_or_else(|| exe_dir.clone());

        let (portable, app_root, stage_dir, repo_root, tinyasr_dir) =
            if portable_tinyasr.join("tinyasr.dll").is_file() {
                (
                    true,
                    exe_dir.clone(),
                    exe_dir.clone(),
                    exe_dir.clone(),
                    portable_tinyasr,
                )
            } else {
                let stage_tinyasr = manifest_stage.join("runtime").join("tinyasr");
                let repo = manifest_stage
                    .parent()
                    .map(Path::to_path_buf)
                    .unwrap_or_else(|| manifest_stage.clone());
                (
                    false,
                    repo.clone(),
                    manifest_stage,
                    repo,
                    stage_tinyasr,
                )
            };

        let profiles_root = if portable {
            let local_profiles = exe_dir.join("profiles");
            if ensure_writable_dir(&local_profiles) {
                local_profiles
            } else {
                local_app_data().join("Scribe").join("profiles")
            }
        } else {
            stage_dir.join("profiles")
        };

        ensure_plain_directory(&profiles_root, true)?;

        let profile_name = resolve_profile_name(is_test)?;
        let profile_dir = profiles_root.join(&profile_name);
        ensure_plain_directory(&profile_dir, true)?;
        ensure_plain_directory(&profile_dir.join("webview"), true)?;

        Ok(Self {
            portable,
            exe_dir,
            app_root,
            repo_root,
            stage_dir,
            profiles_root,
            profile_name,
            profile_dir,
            tinyasr_dir,
        })
    }

    pub fn validate_profile_paths(&self) -> Result<(), String> {
        ensure_plain_directory(&self.profiles_root, false)?;
        ensure_plain_directory(&self.profile_dir, false)?;
        for sub in ["takes", "diagnostic-recordings"] {
            let p = self.profile_dir.join(sub);
            if p.exists() || p.symlink_metadata().is_ok() {
                ensure_plain_directory(&p, false)?;
            }
        }
        Ok(())
    }

    pub fn find_tinyasr_dir(&self) -> Option<PathBuf> {
        let mut candidates = vec![
            self.tinyasr_dir.clone(),
            self.exe_dir.join("stage").join("runtime").join("tinyasr"),
            self.stage_dir.join("runtime").join("tinyasr"),
        ];
        if !self.portable {
            candidates.push(PathBuf::from(r"C:\Users\Administrator\Workspace\tinyasr\target\release"));
        }
        candidates
            .into_iter()
            .find(|dir| dir.join("tinyasr.dll").is_file())
    }

    pub fn tinyasr_unpack_dir(&self, tinyasr_dir: &Path) -> Result<PathBuf, String> {
        let preferred = tinyasr_dir.join("unpacked");
        if ensure_writable_dir(&preferred) {
            return Ok(preferred);
        }
        let fallback = local_app_data().join("Scribe").join("cache").join("tinyasr");
        ensure_plain_directory(&fallback, true)?;
        Ok(fallback)
    }

    pub fn native_search_dirs(&self) -> Vec<PathBuf> {
        let mut dirs = vec![self.exe_dir.join("native")];
        if self.repo_root != self.exe_dir {
            dirs.push(self.repo_root.join("native"));
        }
        dirs.push(local_app_data().join("Scribe").join("native"));
        if !self.portable || std::env::var_os("SCRIBE_DISABLE_LEGACY_SEARCH").is_none() {
            // Only consult legacy dev copy when explicitly present on Paul's PC
            if !self.portable {
                dirs.push(Path::new(WJA_BASE).join("native"));
            }
        }
        dirs
    }

    pub fn find_native_dir(&self) -> Option<PathBuf> {
        if let Ok(override_dir) = std::env::var("SCRIBE_NATIVE_DIR") {
            let p = PathBuf::from(override_dir);
            return if p.join("transcribe.dll").is_file() {
                Some(p)
            } else {
                None
            };
        }
        self.native_search_dirs()
            .into_iter()
            .find(|d| d.join("transcribe.dll").is_file())
    }

    pub fn writable_native_dir(&self) -> Result<PathBuf, String> {
        if let Ok(override_dir) = std::env::var("SCRIBE_NATIVE_DIR") {
            let p = PathBuf::from(override_dir);
            if ensure_writable_dir(&p) {
                return Ok(p);
            }
            return Err("override native dir not writable".into());
        }
        let primary = if self.portable {
            self.exe_dir.join("native")
        } else {
            self.repo_root.join("native")
        };
        if ensure_writable_dir(&primary) {
            return Ok(primary);
        }
        let fallback = local_app_data().join("Scribe").join("native");
        if ensure_writable_dir(&fallback) {
            return Ok(fallback);
        }
        Err("no writable native runtime folder".into())
    }

    pub fn model_search_dirs(&self) -> Vec<PathBuf> {
        let mut dirs = vec![self.exe_dir.join("models")];
        if self.repo_root != self.exe_dir {
            dirs.push(self.repo_root.join("models"));
        }
        dirs.push(local_app_data().join("Scribe").join("models"));
        if !self.portable {
            dirs.push(Path::new(WJA_BASE).join("models"));
        }
        dirs
    }

    pub fn find_model_file(&self, filename: &str) -> Option<PathBuf> {
        if let Ok(override_dir) = std::env::var("SCRIBE_MODELS_DIR") {
            let p = PathBuf::from(override_dir).join(filename);
            return if p.is_file() { Some(p) } else { None };
        }
        self.model_search_dirs()
            .into_iter()
            .map(|d| d.join(filename))
            .find(|p| p.is_file())
    }

    pub fn writable_models_dir(&self) -> Result<PathBuf, String> {
        if let Ok(override_dir) = std::env::var("SCRIBE_MODELS_DIR") {
            let p = PathBuf::from(override_dir);
            if ensure_writable_dir(&p) {
                return Ok(p);
            }
            return Err("override models dir not writable".into());
        }
        let primary = if self.portable {
            self.exe_dir.join("models")
        } else {
            self.repo_root.join("models")
        };
        if ensure_writable_dir(&primary) {
            return Ok(primary);
        }
        let fallback = local_app_data().join("Scribe").join("models");
        if ensure_writable_dir(&fallback) {
            return Ok(fallback);
        }
        Err("no writable models folder".into())
    }
}

pub fn local_app_data() -> PathBuf {
    std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("USERPROFILE").map(PathBuf::from))
        .unwrap_or_else(|| PathBuf::from("."))
}

pub fn valid_profile_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 60
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}

fn resolve_profile_name(is_test: bool) -> Result<String, String> {
    if let Ok(env_name) = std::env::var("NOVA_STAGE_PROFILE") {
        if !env_name.is_empty() {
            if !valid_profile_name(&env_name) {
                return Err("invalid NOVA_STAGE_PROFILE".into());
            }
            return Ok(env_name);
        }
    }
    if let Some(requested) = std::env::args()
        .find_map(|x| x.strip_prefix("--stage-relaunch-test=").map(str::to_owned))
    {
        if !requested.starts_with("stage_test_") || !valid_profile_name(&requested) {
            return Err("invalid test profile".into());
        }
        return Ok(requested);
    }
    let isolated = is_test || std::env::args().any(|x| x == "--stage-smoke");
    if isolated {
        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        return Ok(format!("stage_test_{}_{}", std::process::id(), stamp));
    }
    Ok("stage_user".to_string())
}

pub fn ensure_plain_directory(path: &Path, create: bool) -> Result<(), String> {
    if create && !path.exists() && path.symlink_metadata().is_err() {
        fs::create_dir_all(path).map_err(|e| format!("create_dir {}: {e}", path.display()))?;
    }
    let meta = fs::symlink_metadata(path)
        .map_err(|e| format!("metadata {}: {e}", path.display()))?;
    if !meta.is_dir() || (meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT) != 0 {
        return Err(format!("unsafe directory: {}", path.display()));
    }
    Ok(())
}

pub fn is_safe_file_for_unlink(profile: &Path, item: &Path) -> bool {
    let Some(parent) = item.parent() else {
        return false;
    };
    let Some(parent_name) = parent.file_name() else {
        return false;
    };
    let Ok(profile_canon) = fs::canonicalize(profile) else {
        return false;
    };
    let expected_parent = profile_canon.join(parent_name);
    match fs::symlink_metadata(parent) {
        Ok(meta) => {
            if !meta.is_dir() || (meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT) != 0 {
                return false;
            }
            match fs::canonicalize(parent) {
                Ok(actual) => {
                    if actual != expected_parent {
                        return false;
                    }
                }
                Err(_) => return false,
            }
        }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return true,
        Err(_) => return false,
    }
    match fs::symlink_metadata(item) {
        Ok(meta) => meta.is_file() && (meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT) == 0,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => true,
        Err(_) => false,
    }
}

pub fn ensure_writable_dir(dir: &Path) -> bool {
    if ensure_plain_directory(dir, true).is_err() {
        return false;
    }
    let probe = dir.join(format!(".scribe-write-test-{}", std::process::id()));
    match fs::write(&probe, b"") {
        Ok(()) => {
            let _ = fs::remove_file(&probe);
            true
        }
        Err(_) => false,
    }
}

pub fn atomic_write_bytes(path: &Path, bytes: &[u8]) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        ensure_plain_directory(parent, true)?;
    }
    let tmp = path.with_extension("tmp");
    {
        use std::io::Write;
        let mut f = fs::File::create(&tmp)
            .map_err(|e| format!("create {}: {e}", tmp.display()))?;
        f.write_all(bytes)
            .map_err(|e| format!("write {}: {e}", tmp.display()))?;
        f.flush()
            .map_err(|e| format!("flush {}: {e}", tmp.display()))?;
        let _ = f.sync_all();
    }
    fs::rename(&tmp, path).map_err(|e| format!("rename {}: {e}", path.display()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validates_profile_names() {
        assert!(valid_profile_name("stage_user"));
        assert!(valid_profile_name("stage_test_123-abc"));
        assert!(!valid_profile_name(""));
        assert!(!valid_profile_name("../bad"));
        assert!(!valid_profile_name("bad/name"));
        assert!(!valid_profile_name(&"a".repeat(61)));
    }
}
