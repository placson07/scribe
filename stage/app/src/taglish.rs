use crate::paths::{debug_log, AppPaths};
use libloading::Library;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::ffi::{c_char, c_int, c_void, CStr, CString};
use std::fs::{self, File};
use std::io::{Read, Write};
use std::mem::{align_of, size_of};
use std::path::{Path, PathBuf};
use std::ptr;
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};
use windows::core::PCWSTR;
use windows::Win32::System::LibraryLoader::{
    AddDllDirectory, SetDefaultDllDirectories, LOAD_LIBRARY_SEARCH_DEFAULT_DIRS,
};

pub const RUNTIME_ZIP_NAME: &str = "scribe-taglish-runtime-win64.zip";
pub const RUNTIME_ZIP_BYTES: u64 = 18_039_693;
pub const RUNTIME_ZIP_SHA256: &str =
    "04660bb9b0c1fca8e5f34fd1d1c55030716e11fc751b93146dab84bbc21e61d2";
const DEFAULT_RUNTIME_URL: &str =
    "https://github.com/placson07/scribe/releases/download/v2.0.0/scribe-taglish-runtime-win64.zip";

const TURBO_FILE: &str = "whisper-large-v3-turbo-Q8_0.gguf";
const TURBO_BYTES: u64 = 886_381_728;
const TURBO_SHA256: &str =
    "257aa7ec9121c22c167d5e2c49e3e76b4ba0e6e27ebc13074eba0a80f8190220";
const DEFAULT_TURBO_URL: &str =
    "https://huggingface.co/handy-computer/whisper-large-v3-turbo-gguf/resolve/18ada752005f5fddef499256f9a458d0b37a203a/whisper-large-v3-turbo-Q8_0.gguf";

const LARGE_FILE: &str = "whisper-large-v3-Q8_0.gguf";
const LARGE_SHA256: &str =
    "2fa1a5f179f8a511a53e2108db270aa4af3ce08cd976af4180e2854666bb4ba3";

const TRANSCRIBE_ABI_MODEL_LOAD_PARAMS: c_int = 0;
const TRANSCRIBE_ABI_SESSION_PARAMS: c_int = 1;
const TRANSCRIBE_ABI_RUN_PARAMS: c_int = 2;
const TRANSCRIBE_ABI_EXT: c_int = 12;
const TRANSCRIBE_ABI_DEVICE_INFO: c_int = 13;
const TRANSCRIBE_BACKEND_CPU: c_int = 1;
const TRANSCRIBE_BACKEND_VULKAN: c_int = 3;
const TRANSCRIBE_DEVICE_TYPE_GPU: c_int = 1;
const TRANSCRIBE_EXT_KIND_WHISPER_RUN: u32 = 1_314_015_319;

#[repr(C)]
#[derive(Clone, Copy)]
struct TranscribeExt {
    size: u64,
    kind: u32,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct TranscribeDeviceInfo {
    struct_size: u64,
    name: *const c_char,
    description: *const c_char,
    kind: *const c_char,
    device_id: *const c_char,
    memory_total: u64,
    memory_free: u64,
    device_type: c_int,
    device_uuid: *const c_char,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct TranscribeModelLoadParams {
    struct_size: u64,
    backend: c_int,
    device: *const c_void,
    no_mmap: bool,
    metadata_only: bool,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct TranscribeSessionParams {
    struct_size: u64,
    n_threads: c_int,
    kv_type: c_int,
    n_ctx: i32,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct TranscribeRunParams {
    struct_size: u64,
    task: c_int,
    timestamps: c_int,
    pnc: c_int,
    itn: c_int,
    diarize: c_int,
    language: *const c_char,
    target_language: *const c_char,
    keep_special_tags: bool,
    family: *const TranscribeExt,
    spec_k_drafts: i32,
    vocabulary: *const *const c_char,
    n_vocabulary: i32,
    prompt: *const c_char,
    prefix: *const c_char,
    transcript_style: c_int,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct TranscribeWhisperRunExt {
    ext: TranscribeExt,
    initial_prompt: *const c_char,
    prompt_tokens: *const i32,
    n_prompt_tokens: usize,
    prompt_condition: c_int,
    condition_on_prev_tokens: bool,
    max_prev_context_tokens: i32,
    temperature: f32,
    temperature_inc: f32,
    compression_ratio_thold: f32,
    logprob_thold: f32,
    no_speech_thold: f32,
    seed: u32,
    max_initial_timestamp: f32,
}

const _: () = {
    assert!(size_of::<TranscribeExt>() == 16 && align_of::<TranscribeExt>() == 8);
    assert!(size_of::<TranscribeDeviceInfo>() == 72 && align_of::<TranscribeDeviceInfo>() == 8);
    assert!(size_of::<TranscribeModelLoadParams>() == 32 && align_of::<TranscribeModelLoadParams>() == 8);
    assert!(size_of::<TranscribeSessionParams>() == 24 && align_of::<TranscribeSessionParams>() == 8);
    assert!(size_of::<TranscribeRunParams>() == 112 && align_of::<TranscribeRunParams>() == 8);
    assert!(size_of::<TranscribeWhisperRunExt>() == 80 && align_of::<TranscribeWhisperRunExt>() == 8);
};

type FnAbiSize = unsafe extern "C" fn(c_int) -> usize;
type FnAbiAlign = unsafe extern "C" fn(c_int) -> usize;
type FnInitBackends = unsafe extern "C" fn(*const c_char) -> c_int;
type FnDeviceCount = unsafe extern "C" fn() -> c_int;
type FnDeviceGet = unsafe extern "C" fn(c_int) -> *const c_void;
type FnDeviceInfoInit = unsafe extern "C" fn(*mut TranscribeDeviceInfo);
type FnDeviceGetInfo = unsafe extern "C" fn(*const c_void, *mut TranscribeDeviceInfo) -> c_int;
type FnModelLoadParamsInit = unsafe extern "C" fn(*mut TranscribeModelLoadParams);
type FnModelLoadFile = unsafe extern "C" fn(*const c_char, *const TranscribeModelLoadParams, *mut *mut c_void) -> c_int;
type FnModelFree = unsafe extern "C" fn(*mut c_void);
type FnSessionParamsInit = unsafe extern "C" fn(*mut TranscribeSessionParams);
type FnSessionInit = unsafe extern "C" fn(*mut c_void, *const TranscribeSessionParams, *mut *mut c_void) -> c_int;
type FnSessionFree = unsafe extern "C" fn(*mut c_void);
type FnRunParamsInit = unsafe extern "C" fn(*mut TranscribeRunParams);
type FnWhisperRunExtInit = unsafe extern "C" fn(*mut TranscribeWhisperRunExt);
type FnRun = unsafe extern "C" fn(*mut c_void, *const f32, c_int, *const TranscribeRunParams) -> c_int;
type FnFullText = unsafe extern "C" fn(*mut c_void) -> *const c_char;
type FnStatusString = unsafe extern "C" fn(c_int) -> *const c_char;

struct TranscribeApi {
    _lib: Library,
    init_backends: FnInitBackends,
    device_count: FnDeviceCount,
    device_get: FnDeviceGet,
    device_info_init: FnDeviceInfoInit,
    device_get_info: FnDeviceGetInfo,
    model_load_params_init: FnModelLoadParamsInit,
    model_load_file: FnModelLoadFile,
    model_free: FnModelFree,
    session_params_init: FnSessionParamsInit,
    session_init: FnSessionInit,
    session_free: FnSessionFree,
    run_params_init: FnRunParamsInit,
    whisper_run_ext_init: FnWhisperRunExtInit,
    run: FnRun,
    full_text: FnFullText,
    status_string: FnStatusString,
    abi_size: FnAbiSize,
    abi_align: FnAbiAlign,
}

unsafe impl Send for TranscribeApi {}

impl TranscribeApi {
    fn status_msg(&self, code: c_int) -> String {
        unsafe {
            let ptr = (self.status_string)(code);
            if ptr.is_null() {
                format!("status {code}")
            } else {
                CStr::from_ptr(ptr).to_string_lossy().into_owned()
            }
        }
    }

    fn verify_abi(&self) -> Result<(), String> {
        let checks = [
            ("transcribe_ext", TRANSCRIBE_ABI_EXT, size_of::<TranscribeExt>(), align_of::<TranscribeExt>()),
            ("transcribe_device_info", TRANSCRIBE_ABI_DEVICE_INFO, size_of::<TranscribeDeviceInfo>(), align_of::<TranscribeDeviceInfo>()),
            ("transcribe_model_load_params", TRANSCRIBE_ABI_MODEL_LOAD_PARAMS, size_of::<TranscribeModelLoadParams>(), align_of::<TranscribeModelLoadParams>()),
            ("transcribe_session_params", TRANSCRIBE_ABI_SESSION_PARAMS, size_of::<TranscribeSessionParams>(), align_of::<TranscribeSessionParams>()),
            ("transcribe_run_params", TRANSCRIBE_ABI_RUN_PARAMS, size_of::<TranscribeRunParams>(), align_of::<TranscribeRunParams>()),
        ];
        for (name, id, rs_sz, rs_al) in checks {
            let c_sz = unsafe { (self.abi_size)(id) };
            let c_al = unsafe { (self.abi_align)(id) };
            if c_sz != rs_sz || c_al != rs_al {
                return Err(format!(
                    "transcribe ABI mismatch for {name}: native=({c_sz},{c_al}) rust=({rs_sz},{rs_al})"
                ));
            }
        }
        Ok(())
    }

    fn load_from_dir(native_dir: &Path) -> Result<Self, String> {
        let dll_path = native_dir.join("transcribe.dll");
        if !dll_path.is_file() {
            return Err("transcribe.dll missing".into());
        }
        unsafe {
            let _ = SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
            let wide: Vec<u16> = native_dir
                .to_str()
                .ok_or("invalid native dir")?
                .encode_utf16()
                .chain(std::iter::once(0))
                .collect();
            let _ = AddDllDirectory(PCWSTR(wide.as_ptr()));
            let lib = Library::new(&dll_path).map_err(|e| format!("load transcribe.dll: {e}"))?;
            let api = Self {
                abi_size: *lib.get::<FnAbiSize>(b"transcribe_abi_struct_size\0").map_err(|e| e.to_string())?,
                abi_align: *lib.get::<FnAbiAlign>(b"transcribe_abi_struct_align\0").map_err(|e| e.to_string())?,
                init_backends: *lib.get::<FnInitBackends>(b"transcribe_init_backends\0").map_err(|e| e.to_string())?,
                device_count: *lib.get::<FnDeviceCount>(b"transcribe_device_count\0").map_err(|e| e.to_string())?,
                device_get: *lib.get::<FnDeviceGet>(b"transcribe_device_get\0").map_err(|e| e.to_string())?,
                device_info_init: *lib.get::<FnDeviceInfoInit>(b"transcribe_device_info_init\0").map_err(|e| e.to_string())?,
                device_get_info: *lib.get::<FnDeviceGetInfo>(b"transcribe_device_get_info\0").map_err(|e| e.to_string())?,
                model_load_params_init: *lib.get::<FnModelLoadParamsInit>(b"transcribe_model_load_params_init\0").map_err(|e| e.to_string())?,
                model_load_file: *lib.get::<FnModelLoadFile>(b"transcribe_model_load_file\0").map_err(|e| e.to_string())?,
                model_free: *lib.get::<FnModelFree>(b"transcribe_model_free\0").map_err(|e| e.to_string())?,
                session_params_init: *lib.get::<FnSessionParamsInit>(b"transcribe_session_params_init\0").map_err(|e| e.to_string())?,
                session_init: *lib.get::<FnSessionInit>(b"transcribe_session_init\0").map_err(|e| e.to_string())?,
                session_free: *lib.get::<FnSessionFree>(b"transcribe_session_free\0").map_err(|e| e.to_string())?,
                run_params_init: *lib.get::<FnRunParamsInit>(b"transcribe_run_params_init\0").map_err(|e| e.to_string())?,
                whisper_run_ext_init: *lib.get::<FnWhisperRunExtInit>(b"transcribe_whisper_run_ext_init\0").map_err(|e| e.to_string())?,
                run: *lib.get::<FnRun>(b"transcribe_run\0").map_err(|e| e.to_string())?,
                full_text: *lib.get::<FnFullText>(b"transcribe_full_text\0").map_err(|e| e.to_string())?,
                status_string: *lib.get::<FnStatusString>(b"transcribe_status_string\0").map_err(|e| e.to_string())?,
                _lib: lib,
            };
            api.verify_abi()?;
            let c_dir = CString::new(native_dir.to_str().ok_or("invalid native dir")?)
                .map_err(|e| e.to_string())?;
            let rc = (api.init_backends)(c_dir.as_ptr());
            if rc != 0 {
                return Err(format!("transcribe_init_backends failed: {}", api.status_msg(rc)));
            }
            Ok(api)
        }
    }
}

#[derive(Debug, Clone, Copy)]
pub struct ModelSpec {
    pub key: &'static str,
    pub id: &'static str,
    pub name: &'static str,
    pub file: &'static str,
    pub digest: &'static str,
    pub size_label: &'static str,
    pub bytes: u64,
    pub downloadable: bool,
}

pub fn model_spec(key: &str) -> Result<ModelSpec, String> {
    match key {
        "taglish" => Ok(ModelSpec {
            key: "taglish",
            id: "whisper-large-v3-turbo",
            name: "Whisper large v3 turbo",
            file: TURBO_FILE,
            digest: TURBO_SHA256,
            size_label: "about 845 MB",
            bytes: TURBO_BYTES,
            downloadable: true,
        }),
        "large" => Ok(ModelSpec {
            key: "large",
            id: "whisper-large-v3",
            name: "Whisper large v3",
            file: LARGE_FILE,
            digest: LARGE_SHA256,
            size_label: "about 1.6 GB",
            bytes: 1_668_741_440,
            downloadable: false,
        }),
        _ => Err("unknown whisper model".into()),
    }
}

fn sha256_file(path: &Path) -> Result<String, String> {
    let mut f = File::open(path).map_err(|e| format!("open {}: {e}", path.display()))?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 1 << 16];
    loop {
        let n = f.read(&mut buf).map_err(|e| e.to_string())?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    Ok(hex_lower(&hasher.finalize()))
}

fn hex_lower(bytes: &[u8]) -> String {
    let mut s = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        use std::fmt::Write;
        let _ = write!(&mut s, "{b:02x}");
    }
    s
}

fn runtime_url() -> String {
    std::env::var("SCRIBE_RUNTIME_URL")
        .ok()
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| DEFAULT_RUNTIME_URL.to_string())
}

fn turbo_url() -> String {
    std::env::var("SCRIBE_TURBO_URL")
        .ok()
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| DEFAULT_TURBO_URL.to_string())
}

fn expected_runtime_sha256() -> String {
    std::env::var("SCRIBE_RUNTIME_SHA256")
        .ok()
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| RUNTIME_ZIP_SHA256.to_string())
}

fn expected_turbo_sha256() -> String {
    std::env::var("SCRIBE_TURBO_SHA256")
        .ok()
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| TURBO_SHA256.to_string())
}

#[derive(Debug, Clone)]
pub struct DownloadState {
    pub state: String,
    pub model: Option<String>,
    pub received: u64,
    pub total: u64,
    pub error: Option<String>,
}

impl Default for DownloadState {
    fn default() -> Self {
        Self {
            state: "idle".into(),
            model: None,
            received: 0,
            total: 0,
            error: None,
        }
    }
}

impl DownloadState {
    pub fn to_json(&self) -> Value {
        json!({
            "state": self.state,
            "model": self.model,
            "received": self.received,
            "total": self.total,
            "error": self.error,
        })
    }
}

pub fn offer(paths: &AppPaths, model: &str) -> Result<Value, String> {
    let spec = model_spec(model)?;
    let runtime_present = paths.find_native_dir().is_some();
    let model_present = paths.find_model_file(spec.file).is_some();

    if model_present && runtime_present {
        return Ok(json!({
            "present": true,
            "name": spec.name,
            "message": format!(
                "Use {}? It loads {}, {}, from this PC. It mixes English and Tagalog.",
                spec.name, spec.name, spec.size_label
            ),
            "model": spec.key,
            "download": false,
        }));
    }

    if !model_present && !spec.downloadable {
        return Ok(json!({
            "present": false,
            "name": spec.name,
            "message": format!(
                "{} is not included. {} is {} and is not on this PC. Scribe stays on English.",
                spec.name, spec.name, spec.size_label
            ),
            "model": spec.key,
            "download": false,
        }));
    }

    let message = match (runtime_present, model_present) {
        (false, true) => format!(
            "Download Taglish runtime? It is about 17 MB (GPU/CPU engine). Scribe saves it in its native folder and uses the internet this one time to run {}.",
            spec.name
        ),
        (true, false) => format!(
            "Download {}? It is {}. Scribe saves it in its models folder and uses the internet this one time.",
            spec.name, spec.size_label
        ),
        (false, false) => format!(
            "Download {} and the Taglish engine? It is about 862 MB total (17 MB runtime + 845 MB model). Scribe uses the internet this one time.",
            spec.name
        ),
        (true, true) => unreachable!(),
    };

    Ok(json!({
        "present": false,
        "name": spec.name,
        "message": message,
        "model": spec.key,
        "download": true,
    }))
}

fn download_to_part(
    url: &str,
    part: &Path,
    expected_sha: &str,
    base_received: u64,
    dl_state: &Arc<Mutex<DownloadState>>,
) -> Result<u64, String> {
    if let Some(parent) = part.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let agent = ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(30))
        .timeout_read(Duration::from_secs(60))
        .build();
    let resp = agent
        .get(url)
        .set("User-Agent", "Scribe/2.0.0")
        .call()
        .map_err(|e| format!("http: {e}"))?;
    let mut reader = resp.into_reader();
    let mut out = File::create(part).map_err(|e| format!("create part: {e}"))?;
    let mut hasher = Sha256::new();
    let mut buf = vec![0u8; 1 << 16];
    let mut got = 0u64;
    loop {
        let n = reader.read(&mut buf).map_err(|e| format!("read: {e}"))?;
        if n == 0 {
            break;
        }
        out.write_all(&buf[..n]).map_err(|e| format!("write: {e}"))?;
        hasher.update(&buf[..n]);
        got += n as u64;
        if let Ok(mut st) = dl_state.lock() {
            st.received = base_received + got;
        }
    }
    out.flush().map_err(|e| e.to_string())?;
    let _ = out.sync_all();
    drop(out);

    if let Ok(mut st) = dl_state.lock() {
        st.state = "verifying".into();
    }
    let digest = hex_lower(&hasher.finalize());
    if !digest.eq_ignore_ascii_case(expected_sha) {
        let _ = fs::remove_file(part);
        return Err("integrity".into());
    }
    Ok(got)
}

fn extract_runtime_dlls(zip_path: &Path, target_dir: &Path) -> Result<(), String> {
    fs::create_dir_all(target_dir).map_err(|e| e.to_string())?;
    let staging = target_dir.join(".staging-extract");
    let _ = fs::remove_dir_all(&staging);
    fs::create_dir_all(&staging).map_err(|e| e.to_string())?;

    let f = File::open(zip_path).map_err(|e| e.to_string())?;
    let mut archive = zip::ZipArchive::new(f).map_err(|e| format!("open zip: {e}"))?;
    let mut extracted = Vec::new();
    for i in 0..archive.len() {
        let mut entry = archive.by_index(i).map_err(|e| e.to_string())?;
        if entry.is_dir() {
            continue;
        }
        let name = entry.name().to_string();
        // Reject paths with traversal or subdirectories.
        if name.contains('/') || name.contains('\\') || name.contains("..") {
            let _ = fs::remove_dir_all(&staging);
            return Err("unsafe zip entry".into());
        }
        if !name.to_lowercase().ends_with(".dll") {
            continue;
        }
        let tmp_dst = staging.join(&name);
        let mut out = File::create(&tmp_dst).map_err(|e| e.to_string())?;
        std::io::copy(&mut entry, &mut out).map_err(|e| e.to_string())?;
        out.flush().map_err(|e| e.to_string())?;
        extracted.push(name);
    }
    if !extracted.iter().any(|n| n.eq_ignore_ascii_case("transcribe.dll")) {
        let _ = fs::remove_dir_all(&staging);
        return Err("runtime zip missing transcribe.dll".into());
    }
    for name in extracted {
        let src = staging.join(&name);
        let dst = target_dir.join(&name);
        if dst.exists() {
            let _ = fs::remove_file(&dst);
        }
        fs::rename(&src, &dst).map_err(|e| format!("install {name}: {e}"))?;
    }
    let _ = fs::remove_dir_all(&staging);
    Ok(())
}

pub fn start_download(
    paths: AppPaths,
    model: &str,
    dl_state: Arc<Mutex<DownloadState>>,
) -> Result<Value, String> {
    let spec = model_spec(model)?;
    let need_runtime = paths.find_native_dir().is_none();
    let need_model = paths.find_model_file(spec.file).is_none();
    if need_model && !spec.downloadable {
        return Err("no download for this model".into());
    }
    if !need_runtime && !need_model {
        let mut st = dl_state.lock().unwrap();
        st.state = "done".into();
        st.model = Some(spec.key.into());
        st.received = spec.bytes;
        st.total = spec.bytes;
        st.error = None;
        return Ok(st.to_json());
    }

    let total = (if need_runtime { RUNTIME_ZIP_BYTES } else { 0 })
        + (if need_model { spec.bytes } else { 0 });
    {
        let mut st = dl_state.lock().unwrap();
        if st.state == "downloading" || st.state == "verifying" {
            return Ok(st.to_json());
        }
        st.state = "downloading".into();
        st.model = Some(spec.key.into());
        st.received = 0;
        st.total = total;
        st.error = None;
    }

    let model_key = spec.key.to_string();
    let dl_clone = dl_state.clone();
    thread::spawn(move || {
        let res = (|| -> Result<(), String> {
            let mut completed = 0u64;
            if need_runtime {
                let native_dir = paths.writable_native_dir()?;
                let part = native_dir.join(format!("{RUNTIME_ZIP_NAME}.part"));
                let got = download_to_part(
                    &runtime_url(),
                    &part,
                    &expected_runtime_sha256(),
                    completed,
                    &dl_clone,
                )?;
                extract_runtime_dlls(&part, &native_dir)?;
                let _ = fs::remove_file(&part);
                completed += got;
            }
            if need_model {
                if let Ok(mut st) = dl_clone.lock() {
                    st.state = "downloading".into();
                }
                let models_dir = paths.writable_models_dir()?;
                let target = models_dir.join(spec.file);
                let part = models_dir.join(format!("{}.part", spec.file));
                download_to_part(
                    &turbo_url(),
                    &part,
                    &expected_turbo_sha256(),
                    completed,
                    &dl_clone,
                )?;
                if target.exists() {
                    let _ = fs::remove_file(&target);
                }
                fs::rename(&part, &target).map_err(|e| format!("install model: {e}"))?;
            }
            Ok(())
        })();

        let mut st = dl_clone.lock().unwrap();
        match res {
            Ok(()) => {
                st.state = "done".into();
                st.model = Some(model_key);
                st.received = st.total;
                st.error = None;
            }
            Err(err) => {
                st.state = "error".into();
                st.error = Some(err);
            }
        }
    });

    Ok(dl_state.lock().unwrap().to_json())
}

pub struct TaglishEngine {
    pub current: String,
    pub backend: String,
    pub threads: i32,
    api: Option<TranscribeApi>,
    model: *mut c_void,
    session: *mut c_void,
    loaded_key: Option<String>,
    verified_key: Option<String>,
    cpu_fallback_since: Option<Instant>,
}

const CPU_RETRY_GPU_AFTER: Duration = Duration::from_secs(120);

fn is_runtime_failure(err: &str) -> bool {
    err.starts_with("transcribe_run failed")
}

unsafe impl Send for TaglishEngine {}

impl TaglishEngine {
    pub fn new() -> Self {
        Self {
            current: "taglish".into(),
            backend: "cpu".into(),
            threads: 8,
            api: None,
            model: ptr::null_mut(),
            session: ptr::null_mut(),
            loaded_key: None,
            verified_key: None,
            cpu_fallback_since: None,
        }
    }

    pub fn select(&mut self, key: &str) -> Result<(), String> {
        model_spec(key)?;
        if self.current != key {
            self.close_model();
            self.current = key.to_string();
            self.verified_key = None;
            self.cpu_fallback_since = None;
        }
        Ok(())
    }

    pub fn info(&self) -> Value {
        let spec = model_spec(&self.current).unwrap_or_else(|_| model_spec("taglish").unwrap());
        json!({
            "backend": self.backend,
            "threads": self.threads,
            "name": spec.name,
            "model": spec.id,
        })
    }

    fn ensure_api(&mut self, paths: &AppPaths) -> Result<(), String> {
        if self.api.is_some() {
            return Ok(());
        }
        let native_dir = paths
            .find_native_dir()
            .ok_or_else(|| "Taglish native runtime missing".to_string())?;
        self.api = Some(TranscribeApi::load_from_dir(&native_dir)?);
        Ok(())
    }

    fn pick_vulkan_gpu(api: &TranscribeApi) -> Option<*const c_void> {
        let count = unsafe { (api.device_count)() };
        let mut first_gpu = None;
        for i in 0..count {
            let dev = unsafe { (api.device_get)(i) };
            if dev.is_null() {
                continue;
            }
            let mut info = unsafe { std::mem::zeroed::<TranscribeDeviceInfo>() };
            unsafe {
                (api.device_info_init)(&mut info);
            }
            if unsafe { (api.device_get_info)(dev, &mut info) } != 0 {
                continue;
            }
            let kind = if info.kind.is_null() {
                ""
            } else {
                unsafe { CStr::from_ptr(info.kind) }.to_str().unwrap_or("")
            };
            if kind == "vulkan" && info.device_type == TRANSCRIBE_DEVICE_TYPE_GPU {
                let desc = if info.description.is_null() {
                    ""
                } else {
                    unsafe { CStr::from_ptr(info.description) }
                        .to_str()
                        .unwrap_or("")
                };
                if desc.to_lowercase().contains("nvidia") {
                    return Some(dev);
                }
                if first_gpu.is_none() {
                    first_gpu = Some(dev);
                }
            }
        }
        first_gpu
    }

    fn open_session(
        api: &TranscribeApi,
        model_path: &Path,
        backend: c_int,
        device: *const c_void,
        threads: i32,
    ) -> Result<(*mut c_void, *mut c_void), String> {
        let c_path = CString::new(model_path.to_str().ok_or("invalid model path")?)
            .map_err(|e| e.to_string())?;
        let mut load_params = unsafe { std::mem::zeroed::<TranscribeModelLoadParams>() };
        unsafe {
            (api.model_load_params_init)(&mut load_params);
        }
        load_params.backend = backend;
        load_params.device = device;
        let mut model = ptr::null_mut();
        let rc = unsafe { (api.model_load_file)(c_path.as_ptr(), &load_params, &mut model) };
        if rc != 0 || model.is_null() {
            return Err(format!("model load failed: {}", api.status_msg(rc)));
        }

        let mut sess_params = unsafe { std::mem::zeroed::<TranscribeSessionParams>() };
        unsafe {
            (api.session_params_init)(&mut sess_params);
        }
        sess_params.n_threads = threads;
        let mut session = ptr::null_mut();
        let rc2 = unsafe { (api.session_init)(model, &sess_params, &mut session) };
        if rc2 != 0 || session.is_null() {
            unsafe {
                (api.model_free)(model);
            }
            return Err(format!("session init failed: {}", api.status_msg(rc2)));
        }
        Ok((model, session))
    }

    fn load_session(&mut self, paths: &AppPaths, allow_gpu: bool) -> Result<(), String> {
        if !self.session.is_null() && self.loaded_key.as_deref() == Some(self.current.as_str()) {
            return Ok(());
        }
        self.close_model();
        let spec = model_spec(&self.current)?;
        let model_path = paths
            .find_model_file(spec.file)
            .ok_or_else(|| format!("{} missing", spec.name))?;
        if self.verified_key.as_deref() != Some(self.current.as_str()) {
            let digest = sha256_file(&model_path)?;
            if !digest.eq_ignore_ascii_case(spec.digest) {
                return Err("integrity".into());
            }
            self.verified_key = Some(self.current.clone());
        }
        self.ensure_api(paths)?;
        let api = self.api.as_ref().unwrap();
        let mut had_gpu = false;
        if allow_gpu {
            if let Some(gpu) = Self::pick_vulkan_gpu(api) {
                had_gpu = true;
                match Self::open_session(api, &model_path, TRANSCRIBE_BACKEND_VULKAN, gpu, 4) {
                    Ok((m, s)) => {
                        self.model = m;
                        self.session = s;
                        self.backend = "vulkan".into();
                        self.threads = 4;
                        self.loaded_key = Some(self.current.clone());
                        self.cpu_fallback_since = None;
                        return Ok(());
                    }
                    Err(err) => {
                        debug_log(
                            &paths.profile_dir,
                            &format!("load fallback: vulkan session failed err={err}"),
                        );
                    }
                }
            }
        }
        let (m, s) = Self::open_session(api, &model_path, TRANSCRIBE_BACKEND_CPU, ptr::null(), 8)?;
        self.model = m;
        self.session = s;
        self.backend = "cpu".into();
        self.threads = 8;
        self.loaded_key = Some(self.current.clone());
        if had_gpu {
            self.cpu_fallback_since = Some(Instant::now());
        }
        Ok(())
    }

    pub fn prepare(&mut self, paths: &AppPaths) -> Result<(), String> {
        self.load_session(paths, true)
    }

    fn prepare_cpu(&mut self, paths: &AppPaths) -> Result<(), String> {
        self.close_model();
        self.load_session(paths, false)?;
        self.cpu_fallback_since = Some(Instant::now());
        Ok(())
    }

    pub fn decode(&mut self, data: &[u8], paths: &AppPaths) -> Result<Value, String> {
        if data.len() < 6400 || data.len() % 2 != 0 {
            return Err("invalid audio".into());
        }
        let mut samples = Vec::with_capacity(data.len() / 2);
        let mut max_abs = 0i32;
        for chunk in data.chunks_exact(2) {
            let s = i16::from_le_bytes([chunk[0], chunk[1]]);
            let a = (s as i32).abs();
            if a > max_abs {
                max_abs = a;
            }
            samples.push((s as f32) / 32768.0);
        }
        if max_abs < 120 {
            return Err("no signal".into());
        }
        self.prepare(paths)?;
        let retry_gpu = self.backend == "cpu"
            && self
                .cpu_fallback_since
                .map(|t| t.elapsed() >= CPU_RETRY_GPU_AFTER)
                .unwrap_or(false);
        if retry_gpu {
            debug_log(&paths.profile_dir, "recovery: retry Vulkan GPU after CPU fallback");
            self.close_model();
            self.load_session(paths, true)?;
            if self.backend == "cpu" {
                self.cpu_fallback_since = Some(Instant::now());
            }
            debug_log(
                &paths.profile_dir,
                &format!("recovery: Vulkan retry backend={}", self.backend),
            );
        }
        match self.run_once(&samples, data.len()) {
            Ok(v) => Ok(v),
            Err(err) if is_runtime_failure(&err) => {
                debug_log(
                    &paths.profile_dir,
                    &format!("recovery: decode failed backend={} err={err}", self.backend),
                );
                self.recover_after_runtime_failure(paths, &samples, data.len())
            }
            Err(err) => Err(err),
        }
    }

    fn run_once(&self, samples: &[f32], byte_len: usize) -> Result<Value, String> {
        let api = self.api.as_ref().ok_or("unavailable")?;
        let spec = model_spec(&self.current)?;

        let mut ext = unsafe { std::mem::zeroed::<TranscribeWhisperRunExt>() };
        unsafe {
            (api.whisper_run_ext_init)(&mut ext);
        }
        ext.ext.size = size_of::<TranscribeWhisperRunExt>() as u64;
        ext.ext.kind = TRANSCRIBE_EXT_KIND_WHISPER_RUN;
        ext.temperature = 0.0;
        ext.temperature_inc = 0.0;
        ext.condition_on_prev_tokens = false;

        let mut run_params = unsafe { std::mem::zeroed::<TranscribeRunParams>() };
        unsafe {
            (api.run_params_init)(&mut run_params);
        }
        run_params.timestamps = 0;
        run_params.language = ptr::null();
        run_params.family = &ext.ext as *const TranscribeExt;

        let started = Instant::now();
        let rc = unsafe {
            (api.run)(
                self.session,
                samples.as_ptr(),
                samples.len() as c_int,
                &run_params,
            )
        };
        if rc != 0 {
            return Err(format!("transcribe_run failed: {}", api.status_msg(rc)));
        }
        let text_ptr = unsafe { (api.full_text)(self.session) };
        let text = if text_ptr.is_null() {
            String::new()
        } else {
            unsafe { CStr::from_ptr(text_ptr) }
                .to_string_lossy()
                .trim()
                .to_string()
        };
        let elapsed_ms = started.elapsed().as_millis() as u64;
        if text.is_empty() {
            return Err("no_text".into());
        }
        Ok(json!({
            "text": text,
            "inference": elapsed_ms,
            "seconds": ((byte_len as f64 / 32000.0) * 100.0).round() / 100.0,
            "model": spec.id,
            "engine": {
                "model": spec.id,
                "backend": self.backend,
                "name": spec.name,
                "id": Value::Null,
                "threads": self.threads,
            },
        }))
    }

    fn recover_after_runtime_failure(
        &mut self,
        paths: &AppPaths,
        samples: &[f32],
        byte_len: usize,
    ) -> Result<Value, String> {
        let failed_backend = self.backend.clone();
        self.close_model();
        self.api = None;
        match self.load_session(paths, true) {
            Ok(()) => {
                debug_log(
                    &paths.profile_dir,
                    &format!("recovery: runtime reloaded backend={}", self.backend),
                );
                match self.run_once(samples, byte_len) {
                    Ok(v) => {
                        debug_log(
                            &paths.profile_dir,
                            &format!("recovery: retry ok backend={}", self.backend),
                        );
                        return Ok(v);
                    }
                    Err(err) if is_runtime_failure(&err) => {
                        debug_log(
                            &paths.profile_dir,
                            &format!("recovery: retry failed backend={} err={err}", self.backend),
                        );
                        if self.backend == "cpu" {
                            return Err(err);
                        }
                    }
                    Err(err) => return Err(err),
                }
            }
            Err(err) => {
                debug_log(
                    &paths.profile_dir,
                    &format!("recovery: reload failed err={err}"),
                );
            }
        }
        debug_log(
            &paths.profile_dir,
            &format!("recovery: switching to CPU after {failed_backend} failure"),
        );
        self.prepare_cpu(paths)?;
        match self.run_once(samples, byte_len) {
            Ok(v) => {
                debug_log(&paths.profile_dir, "recovery: CPU fallback ok");
                Ok(v)
            }
            Err(err) => Err(err),
        }
    }

    pub fn close_model(&mut self) {
        if let Some(ref api) = self.api {
            if !self.session.is_null() {
                unsafe {
                    (api.session_free)(self.session);
                }
                self.session = ptr::null_mut();
            }
            if !self.model.is_null() {
                unsafe {
                    (api.model_free)(self.model);
                }
                self.model = ptr::null_mut();
            }
        }
        self.loaded_key = None;
        self.backend = "cpu".into();
        self.threads = 8;
    }
}

impl Drop for TaglishEngine {
    fn drop(&mut self) {
        self.close_model();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{BufRead, BufReader};
    use std::net::TcpListener;

    fn extract_wav_pcm(wav: &[u8]) -> Vec<u8> {
        let mut pos = 12usize;
        while pos + 8 <= wav.len() {
            let id = &wav[pos..pos + 4];
            let sz = u32::from_le_bytes(wav[pos + 4..pos + 8].try_into().unwrap()) as usize;
            pos += 8;
            if id == b"data" {
                return wav[pos..(pos + sz).min(wav.len())].to_vec();
            }
            pos = pos.saturating_add(sz + (sz % 2));
        }
        panic!("no data chunk");
    }

    #[test]
    fn live_taglish_abi_vulkan_turbo_and_large_v3() {
        let paths = AppPaths::resolve(true).unwrap();
        if paths.find_native_dir().is_none() {
            println!("Skipping Taglish live test (native/ missing)");
            return;
        }
        let zip_path = PathBuf::from(std::env::var_os("USERPROFILE").unwrap())
            .join("Documents")
            .join("Nova voice set.zip");
        if !zip_path.is_file() {
            println!("Skipping Taglish live test (Nova voice set.zip missing)");
            return;
        }
        let mut archive = zip::ZipArchive::new(File::open(&zip_path).unwrap()).unwrap();
        let mut wav_bytes = Vec::new();
        archive.by_name("0.wav").unwrap().read_to_end(&mut wav_bytes).unwrap();
        let pcm = extract_wav_pcm(&wav_bytes);

        let mut engine = TaglishEngine::new();
        for key in ["taglish", "large"] {
            let spec = model_spec(key).unwrap();
            if paths.find_model_file(spec.file).is_none() {
                println!("Skipping {key} (model missing)");
                continue;
            }
            engine.select(key).unwrap();
            let t0 = Instant::now();
            engine.prepare(&paths).unwrap();
            let load_ms = t0.elapsed().as_millis();
            let res = engine.decode(&pcm, &paths).unwrap();
            println!(
                "Taglish [{key}] backend={} load={}ms decode={}ms text={:?}",
                engine.backend, load_ms, res["inference"], res["text"]
            );
            assert_eq!(engine.backend, "vulkan", "expected Vulkan GPU for {key}");
            assert!(!res["text"].as_str().unwrap_or("").is_empty());
        }
        engine.close_model();
    }

    fn serve_bytes_once(payload: Vec<u8>) -> String {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap();
        thread::spawn(move || {
            if let Ok((mut stream, _)) = listener.accept() {
                let mut reader = BufReader::new(stream.try_clone().unwrap());
                let mut line = String::new();
                while reader.read_line(&mut line).unwrap_or(0) > 0 {
                    if line.trim().is_empty() {
                        break;
                    }
                    line.clear();
                }
                let header = format!(
                    "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                    payload.len()
                );
                let _ = stream.write_all(header.as_bytes());
                let _ = stream.write_all(&payload);
                let _ = stream.flush();
            }
        });
        format!("http://{addr}/asset")
    }

    #[test]
    fn download_verifies_sha256_extracts_zip_and_rejects_bad_digest() {
        let tmp = std::env::temp_dir().join(format!("scribe_dl_test_{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&tmp).unwrap();
        let native_dir = tmp.join("native");
        let models_dir = tmp.join("models");
        fs::create_dir_all(&native_dir).unwrap();
        fs::create_dir_all(&models_dir).unwrap();

        // Build a minimal runtime zip containing transcribe.dll
        let zip_buf = {
            let cursor = std::io::Cursor::new(Vec::new());
            let mut zw = zip::ZipWriter::new(cursor);
            zw.start_file("transcribe.dll", zip::write::SimpleFileOptions::default()).unwrap();
            zw.write_all(b"MZ-fake-dll").unwrap();
            zw.finish().unwrap().into_inner()
        };
        let zip_sha = hex_lower(&Sha256::digest(&zip_buf));
        let model_bytes = b"GGUF-fake-model".to_vec();
        let model_sha = hex_lower(&Sha256::digest(&model_bytes));

        let url_rt = serve_bytes_once(zip_buf);
        let dl_state = Arc::new(Mutex::new(DownloadState::default()));
        let rt_part = native_dir.join("test.zip.part");
        download_to_part(&url_rt, &rt_part, &zip_sha, 0, &dl_state).unwrap();
        extract_runtime_dlls(&rt_part, &native_dir).unwrap();
        assert!(native_dir.join("transcribe.dll").is_file());
        assert_eq!(fs::read(native_dir.join("transcribe.dll")).unwrap(), b"MZ-fake-dll");

        // Model download + verify
        let url_m = serve_bytes_once(model_bytes);
        let m_part = models_dir.join("model.gguf.part");
        download_to_part(&url_m, &m_part, &model_sha, 0, &dl_state).unwrap();
        assert!(m_part.is_file());

        // Bad SHA-256 rejected and partial removed
        let url_bad = serve_bytes_once(b"corrupted".to_vec());
        let bad_part = models_dir.join("bad.gguf.part");
        let err = download_to_part(&url_bad, &bad_part, &model_sha, 0, &dl_state).unwrap_err();
        assert_eq!(err, "integrity");
        assert!(!bad_part.exists());

        // Path traversal zip rejected
        let bad_zip = {
            let cursor = std::io::Cursor::new(Vec::new());
            let mut zw = zip::ZipWriter::new(cursor);
            zw.start_file("../evil.dll", zip::write::SimpleFileOptions::default()).unwrap();
            zw.write_all(b"evil").unwrap();
            zw.finish().unwrap().into_inner()
        };
        let bad_zip_path = tmp.join("bad.zip");
        fs::write(&bad_zip_path, bad_zip).unwrap();
        assert!(extract_runtime_dlls(&bad_zip_path, &tmp.join("out")).is_err());

        let _ = fs::remove_dir_all(&tmp);
    }

    fn fixture_wav_16k() -> Option<(Vec<u8>, Vec<f32>)> {
        let wav_path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("..")
            .join("..")
            .join("tests")
            .join("_tinyasr_en.wav");
        if !wav_path.is_file() {
            return None;
        }
        let wav = fs::read(&wav_path).ok()?;
        let pcm = extract_wav_pcm(&wav);
        let rate = u32::from_le_bytes([wav[24], wav[25], wav[26], wav[27]]).max(1);
        let src: Vec<i16> = pcm
            .chunks_exact(2)
            .map(|c| i16::from_le_bytes([c[0], c[1]]))
            .collect();
        if src.is_empty() {
            return None;
        }
        let n_out = ((src.len() as u64 * 16000) / rate as u64) as usize;
        let mut samples = Vec::with_capacity(n_out);
        for i in 0..n_out {
            let pos = i as f64 * rate as f64 / 16000.0;
            let idx = pos.floor() as usize;
            let frac = pos - idx as f64;
            let a = src[idx.min(src.len() - 1)] as f64;
            let b = src[(idx + 1).min(src.len() - 1)] as f64;
            samples.push(((a + (b - a) * frac) / 32768.0) as f32);
        }
        let mut pcm16 = Vec::with_capacity(samples.len() * 2);
        for s in &samples {
            let v = (s * 32768.0).round().clamp(-32768.0, 32767.0) as i16;
            pcm16.extend_from_slice(&v.to_le_bytes());
        }
        Some((pcm16, samples))
    }

    #[test]
    fn live_taglish_cpu_fallback_turbo() {
        let paths = AppPaths::resolve(true).unwrap();
        let Some(native_dir) = paths.find_native_dir() else {
            return;
        };
        let Some(model_path) = paths.find_model_file(TURBO_FILE) else {
            return;
        };
        let Some((pcm, _)) = fixture_wav_16k() else {
            println!("Skipping CPU fallback live test (fixture wav missing)");
            return;
        };
        let api = TranscribeApi::load_from_dir(&native_dir).unwrap();
        let t0 = Instant::now();
        let (m, s) = TaglishEngine::open_session(&api, &model_path, TRANSCRIBE_BACKEND_CPU, ptr::null(), 8).unwrap();
        let load_ms = t0.elapsed().as_millis();
        let mut eng = TaglishEngine {
            current: "taglish".into(),
            loaded_key: Some("taglish".into()),
            backend: "cpu".into(),
            threads: 8,
            api: Some(api),
            model: m,
            session: s,
            verified_key: Some("taglish".into()),
            cpu_fallback_since: None,
        };
        let res = eng.decode(&pcm, &paths).unwrap();
        println!(
            "Taglish CPU-only [turbo] load={}ms decode={}ms text={:?}",
            load_ms, res["inference"], res["text"]
        );
        assert_eq!(res["engine"]["backend"].as_str(), Some("cpu"));
        assert!(!res["text"].as_str().unwrap_or("").is_empty());
        eng.close_model();
    }

    #[test]
    fn runtime_failure_classification() {
        assert!(is_runtime_failure("transcribe_run failed: out of memory"));
        assert!(is_runtime_failure("transcribe_run failed: device lost"));
        assert!(!is_runtime_failure("no_text"));
        assert!(!is_runtime_failure("no signal"));
        assert!(!is_runtime_failure("invalid audio"));
        assert!(!is_runtime_failure("model load failed: out of memory"));
    }

    #[test]
    fn live_runtime_recovery_reloads_vulkan_large() {
        let paths = AppPaths::resolve(true).unwrap();
        if paths.find_native_dir().is_none() {
            println!("Skipping runtime recovery live test (native/ missing)");
            return;
        }
        let Ok(spec) = model_spec("large") else { return };
        if paths.find_model_file(spec.file).is_none() {
            println!("Skipping runtime recovery live test (large model missing)");
            return;
        }
        let Some((pcm, samples)) = fixture_wav_16k() else {
            println!("Skipping runtime recovery live test (fixture wav missing)");
            return;
        };
        let mut engine = TaglishEngine::new();
        engine.select("large").unwrap();
        engine.prepare(&paths).unwrap();
        if engine.backend != "vulkan" {
            println!("Skipping runtime recovery live test (no Vulkan GPU)");
            engine.close_model();
            return;
        }
        let byte_len = pcm.len();
        let t0 = Instant::now();
        let res = engine
            .recover_after_runtime_failure(&paths, &samples, byte_len)
            .expect("runtime recovery should decode on reloaded Vulkan session");
        println!(
            "Runtime recovery [large] backend={} ms={} text={:?}",
            engine.backend,
            t0.elapsed().as_millis(),
            res["text"]
        );
        assert_eq!(engine.backend, "vulkan");
        assert!(!res["text"].as_str().unwrap_or("").is_empty());
        engine.close_model();
    }
}
