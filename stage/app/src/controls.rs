use crate::paths::atomic_write_bytes;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};
use windows::core::PCWSTR;
use windows::Win32::Media::Audio::{PlaySoundW, SND_ALIAS, SND_ASYNC, SND_NODEFAULT};
use windows::Win32::System::Registry::{
    RegCloseKey, RegCreateKeyExW, RegDeleteValueW, RegOpenKeyExW, RegQueryValueExW, RegSetValueExW,
    HKEY, HKEY_CURRENT_USER, KEY_READ, KEY_SET_VALUE, REG_OPTION_NON_VOLATILE, REG_SZ,
    REG_VALUE_TYPE,
};

const RUN_KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Run";
const RUN_VALUE: &str = "NovaDictation";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ControlsOptions {
    #[serde(default)]
    pub device: String,
    #[serde(default = "default_mode")]
    pub mode: String,
    #[serde(default)]
    pub position: i32,
    #[serde(default = "default_size")]
    pub size: i32,
    #[serde(default)]
    pub sounds: bool,
    #[serde(default)]
    pub review: bool,
    #[serde(default)]
    pub wake_enabled: bool,
    #[serde(default = "default_silence")]
    pub wake_silence_sec: i32,
    #[serde(default = "default_theme")]
    pub theme: String,
}

fn default_theme() -> String {
    "system".to_string()
}

fn default_mode() -> String {
    "hold".to_string()
}

fn default_size() -> i32 {
    100
}

fn default_silence() -> i32 {
    3
}

impl Default for ControlsOptions {
    fn default() -> Self {
        Self {
            device: String::new(),
            mode: "hold".to_string(),
            position: 0,
            size: 100,
            sounds: false,
            review: false,
            wake_enabled: false,
            wake_silence_sec: 3,
            theme: "system".to_string(),
        }
    }
}

impl ControlsOptions {
    pub fn validate(mut self) -> Result<Self, String> {
        if !matches!(self.mode.as_str(), "hold" | "toggle" | "double") {
            return Err("invalid mode".into());
        }
        if !matches!(self.position, 0 | 1 | 2) {
            return Err("invalid position".into());
        }
        if !matches!(self.size, 85 | 100 | 120) {
            return Err("invalid size".into());
        }
        if self.device.chars().count() > 512 {
            return Err("device name too long".into());
        }
        if !(2..=10).contains(&self.wake_silence_sec) {
            self.wake_silence_sec = 3;
        }
        if !matches!(self.theme.as_str(), "system" | "light" | "dark") {
            self.theme = "system".to_string();
        }
        // Dropped legacy modes stay forced off.
        self.review = false;
        self.wake_enabled = false;
        Ok(self)
    }

    pub fn is_double_mode(&self) -> bool {
        matches!(self.mode.as_str(), "double" | "toggle")
    }
}

pub struct Controls {
    path: PathBuf,
    pub options: ControlsOptions,
}

impl Controls {
    pub fn open(profile_dir: &Path) -> Self {
        let path = profile_dir.join("controls.json");
        let first_run = !path.exists();
        let mut options = ControlsOptions::default();
        if let Ok(raw) = fs::read_to_string(&path) {
            if let Ok(parsed) = serde_json::from_str::<ControlsOptions>(&raw) {
                if let Ok(valid) = parsed.validate() {
                    let needs_rewrite = {
                        let v: Value = serde_json::from_str(&raw).unwrap_or(Value::Null);
                        v.get("review").and_then(Value::as_bool) == Some(true)
                            || v.get("wake_enabled").and_then(Value::as_bool) == Some(true)
                    };
                    options = valid;
                    if needs_rewrite {
                        if let Ok(bytes) = serde_json::to_vec(&options) {
                            let _ = atomic_write_bytes(&path, &bytes);
                        }
                    }
                }
            }
        } else if first_run {
            if !test_mode() {
                let _ = autostart(Some(true));
            }
            if let Ok(bytes) = serde_json::to_vec(&options) {
                let _ = atomic_write_bytes(&path, &bytes);
            }
        }
        Self { path, options }
    }

    pub fn save(&mut self, raw: &Value) -> Result<(), String> {
        let obj = raw
            .as_object()
            .ok_or_else(|| "invalid controls payload".to_string())?;
        let startup = match obj.get("startup") {
            Some(v) => v.as_bool().ok_or_else(|| "startup must be bool".to_string())?,
            None => false,
        };
        let device = match obj.get("device") {
            Some(v) => v.as_str().ok_or_else(|| "invalid device".to_string())?.to_string(),
            None => String::new(),
        };
        let mode = match obj.get("mode") {
            Some(v) => v.as_str().ok_or_else(|| "invalid mode".to_string())?.to_string(),
            None => "hold".to_string(),
        };
        let position = match obj.get("position") {
            Some(v) => v.as_i64().ok_or_else(|| "invalid position".to_string())? as i32,
            None => 0,
        };
        let size = match obj.get("size") {
            Some(v) => v.as_i64().ok_or_else(|| "invalid size".to_string())? as i32,
            None => 100,
        };
        let sounds = match obj.get("sounds") {
            Some(v) => v.as_bool().ok_or_else(|| "invalid sounds".to_string())?,
            None => false,
        };
        let wake_silence_sec = obj
            .get("wake_silence_sec")
            .and_then(Value::as_i64)
            .map(|n| n as i32)
            .unwrap_or(self.options.wake_silence_sec);
        let theme = obj
            .get("theme")
            .and_then(Value::as_str)
            .map(str::to_string)
            .unwrap_or_else(|| self.options.theme.clone());

        let fresh = ControlsOptions {
            device,
            mode,
            position,
            size,
            sounds,
            review: false,
            wake_enabled: false,
            wake_silence_sec,
            theme,
        }
        .validate()?;

        let bytes = serde_json::to_vec(&fresh).map_err(|e| e.to_string())?;
        let is_test = test_mode();
        let previous = if is_test { None } else { read_startup() };
        autostart(Some(startup))?;
        if let Err(e) = atomic_write_bytes(&self.path, &bytes) {
            if !is_test && read_startup() != previous {
                let _ = write_startup(previous.as_deref());
            }
            return Err(e);
        }
        self.options = fresh;
        Ok(())
    }

    pub fn to_json(&self, devices: Vec<String>) -> Value {
        json!({
            "settings": self.options,
            "devices": devices,
            "startup": autostart(None).unwrap_or(false),
        })
    }

    pub fn play_sound(&self, start: bool) {
        if !self.options.sounds {
            return;
        }
        let alias = if start {
            "SystemAsterisk"
        } else {
            "SystemDefault"
        };
        let wide = to_wide(alias);
        unsafe {
            let _ = PlaySoundW(PCWSTR(wide.as_ptr()), None, SND_ALIAS | SND_ASYNC | SND_NODEFAULT);
        }
    }
}

fn test_mode() -> bool {
    std::env::var_os("NOVA_TEST").is_some_and(|v| !v.is_empty())
        || std::env::var_os("NOVA_REPLAY").is_some_and(|v| !v.is_empty())
        || std::env::var_os("NOVA_EXE").is_none()
}

fn to_wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

fn startup_target(exe: &Path) -> String {
    format!("\"{}\" --tray", exe.display())
}

fn owned_startup(prior: Option<&str>, exe: &Path) -> bool {
    let Some(prior) = prior else {
        return false;
    };
    let mut owned = vec![startup_target(exe)];
    for name in [
        "scribe.exe",
        "nova-lab.exe",
        "Nova-1.9.1.exe",
        "Nova-1.8.1.exe",
        "Nova-1.8.exe",
        "Nova-1.5.exe",
        "Nova-1.4.exe",
        "Nova-1.3.exe",
    ] {
        owned.push(startup_target(&exe.with_file_name(name)));
    }
    owned.iter().any(|candidate| candidate.eq_ignore_ascii_case(prior))
}

fn read_startup() -> Option<String> {
    let key_w = to_wide(RUN_KEY);
    let val_w = to_wide(RUN_VALUE);
    unsafe {
        let mut hkey = HKEY::default();
        if RegOpenKeyExW(HKEY_CURRENT_USER, PCWSTR(key_w.as_ptr()), 0, KEY_READ, &mut hkey).is_err()
        {
            return None;
        }
        let mut kind = REG_VALUE_TYPE::default();
        let mut size: u32 = 0;
        let query = RegQueryValueExW(
            hkey,
            PCWSTR(val_w.as_ptr()),
            None,
            Some(&mut kind),
            None,
            Some(&mut size),
        );
        if query.is_err() || size == 0 || kind != REG_SZ {
            let _ = RegCloseKey(hkey);
            return None;
        }
        let mut buf = vec![0u16; (size as usize).div_ceil(2)];
        let ok = RegQueryValueExW(
            hkey,
            PCWSTR(val_w.as_ptr()),
            None,
            Some(&mut kind),
            Some(buf.as_mut_ptr() as *mut u8),
            Some(&mut size),
        )
        .is_ok();
        let _ = RegCloseKey(hkey);
        if !ok {
            return None;
        }
        let end = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
        Some(String::from_utf16_lossy(&buf[..end]))
    }
}

fn write_startup(value: Option<&str>) -> Result<(), String> {
    let key_w = to_wide(RUN_KEY);
    let val_w = to_wide(RUN_VALUE);
    unsafe {
        let mut hkey = HKEY::default();
        RegCreateKeyExW(
            HKEY_CURRENT_USER,
            PCWSTR(key_w.as_ptr()),
            0,
            None,
            REG_OPTION_NON_VOLATILE,
            KEY_SET_VALUE,
            None,
            &mut hkey,
            None,
        )
        .ok()
        .map_err(|e| format!("open run key: {e}"))?;
        let res = match value {
            None => {
                let del = RegDeleteValueW(hkey, PCWSTR(val_w.as_ptr()));
                if del.is_err() {
                    Ok(())
                } else {
                    Ok(())
                }
            }
            Some(text) => {
                let wide = to_wide(text);
                let bytes = std::slice::from_raw_parts(wide.as_ptr() as *const u8, wide.len() * 2);
                RegSetValueExW(hkey, PCWSTR(val_w.as_ptr()), 0, REG_SZ, Some(bytes))
                    .ok()
                    .map_err(|e| format!("write run key: {e}"))
            }
        };
        let _ = RegCloseKey(hkey);
        res
    }
}

pub fn autostart(enable: Option<bool>) -> Result<bool, String> {
    if test_mode() {
        return Ok(false);
    }
    let Some(exe_os) = std::env::var_os("NOVA_EXE") else {
        return Ok(false);
    };
    let exe = PathBuf::from(exe_os);
    let prior = read_startup();
    let Some(want) = enable else {
        return Ok(owned_startup(prior.as_deref(), &exe));
    };
    if prior.is_some() && !owned_startup(prior.as_deref(), &exe) {
        if !want {
            return Ok(false);
        }
        return Err("Startup entry already exists".into());
    }
    let target = if want {
        Some(startup_target(&exe))
    } else {
        None
    };
    if prior.as_deref() != target.as_deref() {
        write_startup(target.as_deref())?;
    }
    Ok(want)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn owned_startup_recognizes_old_names() {
        let exe = Path::new(r"C:\apps\scribe.exe");
        assert!(owned_startup(Some(r#""C:\apps\scribe.exe" --tray"#), exe));
        assert!(owned_startup(Some(r#""C:\apps\nova-lab.exe" --tray"#), exe));
        assert!(owned_startup(Some(r#""C:\apps\Nova-1.5.exe" --tray"#), exe));
        assert!(!owned_startup(Some(r#""C:\other\app.exe" --tray"#), exe));
    }

    #[test]
    fn validates_controls_and_forces_legacy_flags_off() {
        let ok = ControlsOptions {
            device: "".into(),
            mode: "double".into(),
            position: 1,
            size: 120,
            sounds: true,
            review: true,
            wake_enabled: true,
            wake_silence_sec: 99,
            theme: "invalid".into(),
        }
        .validate()
        .unwrap();
        assert!(!ok.review && !ok.wake_enabled && ok.wake_silence_sec == 3 && ok.theme == "system");
        assert!(ControlsOptions {
            size: 99,
            ..Default::default()
        }
        .validate()
        .is_err());
    }
}
