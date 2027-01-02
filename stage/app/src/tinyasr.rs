use crate::paths::AppPaths;
use flate2::read::GzDecoder;
use libloading::{Library, Symbol};
use serde_json::{json, Value};
use std::ffi::{c_char, c_float, c_int, c_void, CStr, CString};
use std::fs::{self, File};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::ptr;
use std::time::Instant;

const PACK: &str = "en-ru-uk";
const LANG: &str = "en";

type FnLoadFile = unsafe extern "C" fn(*const c_char, *const c_char, *mut c_char, usize) -> *mut c_void;
type FnSetThreads = unsafe extern "C" fn(*mut c_void, u32);
type FnFileNew = unsafe extern "C" fn(*mut c_void, *const c_char, u32, *mut c_char, usize) -> *mut c_void;
type FnFilePush = unsafe extern "C" fn(*mut c_void, *const c_float, usize);
type FnFileFinish = unsafe extern "C" fn(*mut c_void);
type FnFileNext = unsafe extern "C" fn(*mut c_void) -> *const c_char;
type FnFileFree = unsafe extern "C" fn(*mut c_void);
type FnFileSetContext = unsafe extern "C" fn(*mut c_void, *const c_char, *const c_char, *const c_char, c_float);
type FnSessionNew = unsafe extern "C" fn(*mut c_void, *const c_char, *const c_void, u32, c_int, *mut c_char, usize) -> *mut c_void;
type FnSessionPush = unsafe extern "C" fn(*mut c_void, *const c_float, usize) -> *const c_char;
type FnSessionFinish = unsafe extern "C" fn(*mut c_void) -> *const c_char;
type FnSessionFree = unsafe extern "C" fn(*mut c_void);
type FnSessionSetContext = unsafe extern "C" fn(*mut c_void, *const c_char, *const c_char, *const c_char, c_float);
type FnFree = unsafe extern "C" fn(*mut c_void);

struct Api {
    _lib: Library,
    load_file: FnLoadFile,
    set_threads: FnSetThreads,
    file_new: FnFileNew,
    file_push: FnFilePush,
    file_finish: FnFileFinish,
    file_next: FnFileNext,
    file_free: FnFileFree,
    file_set_context: FnFileSetContext,
    session_new: FnSessionNew,
    session_push: FnSessionPush,
    session_finish: FnSessionFinish,
    session_free: FnSessionFree,
    session_set_context: FnSessionSetContext,
    free: FnFree,
}

unsafe impl Send for Api {}

impl Api {
    unsafe fn load(dll_path: &Path) -> Result<Self, String> {
        let lib = Library::new(dll_path).map_err(|e| format!("load tinyasr.dll: {e}"))?;
        let load_file = *lib.get::<FnLoadFile>(b"tinyasr_load_file\0").map_err(|e| e.to_string())?;
        let set_threads = *lib.get::<FnSetThreads>(b"tinyasr_set_threads\0").map_err(|e| e.to_string())?;
        let file_new = *lib.get::<FnFileNew>(b"tinyasr_file_new\0").map_err(|e| e.to_string())?;
        let file_push = *lib.get::<FnFilePush>(b"tinyasr_file_push\0").map_err(|e| e.to_string())?;
        let file_finish = *lib.get::<FnFileFinish>(b"tinyasr_file_finish\0").map_err(|e| e.to_string())?;
        let file_next = *lib.get::<FnFileNext>(b"tinyasr_file_next\0").map_err(|e| e.to_string())?;
        let file_free = *lib.get::<FnFileFree>(b"tinyasr_file_free\0").map_err(|e| e.to_string())?;
        let file_set_context = *lib
            .get::<FnFileSetContext>(b"tinyasr_file_set_context\0")
            .map_err(|e| e.to_string())?;
        let session_new = *lib
            .get::<FnSessionNew>(b"tinyasr_session_new\0")
            .map_err(|e| e.to_string())?;
        let session_push = *lib
            .get::<FnSessionPush>(b"tinyasr_session_push\0")
            .map_err(|e| e.to_string())?;
        let session_finish = *lib
            .get::<FnSessionFinish>(b"tinyasr_session_finish\0")
            .map_err(|e| e.to_string())?;
        let session_free = *lib
            .get::<FnSessionFree>(b"tinyasr_session_free\0")
            .map_err(|e| e.to_string())?;
        let session_set_context = *lib
            .get::<FnSessionSetContext>(b"tinyasr_session_set_context\0")
            .map_err(|e| e.to_string())?;
        let free = *lib.get::<FnFree>(b"tinyasr_free\0").map_err(|e| e.to_string())?;
        let _: Option<Symbol<'_, FnFree>> = None;
        Ok(Self {
            _lib: lib,
            load_file,
            set_threads,
            file_new,
            file_push,
            file_finish,
            file_next,
            file_free,
            file_set_context,
            session_new,
            session_push,
            session_finish,
            session_free,
            session_set_context,
            free,
        })
    }
}

fn gunzip(src: &Path, dest: &Path) -> Result<PathBuf, String> {
    if let Some(parent) = dest.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let src_len = fs::metadata(src).map_err(|e| e.to_string())?.len();
    if let Ok(meta) = fs::metadata(dest) {
        if meta.len() >= src_len {
            return Ok(dest.to_path_buf());
        }
    }
    let tmp = dest.with_extension("partial");
    let input = File::open(src).map_err(|e| e.to_string())?;
    let mut decoder = GzDecoder::new(input);
    let mut output = File::create(&tmp).map_err(|e| e.to_string())?;
    io::copy(&mut decoder, &mut output).map_err(|e| e.to_string())?;
    output.flush().map_err(|e| e.to_string())?;
    drop(output);
    fs::rename(&tmp, dest).map_err(|e| e.to_string())?;
    Ok(dest.to_path_buf())
}

fn finished_sentence(text: &str) -> String {
    let cleaned = text.trim_end();
    if let Some(prefix) = cleaned.strip_suffix("...") {
        return format!("{}.", prefix.trim_end());
    }
    if let Some(prefix) = cleaned.strip_suffix('…') {
        return format!("{}.", prefix.trim_end());
    }
    cleaned.to_string()
}

fn words_text(words: &[Value]) -> String {
    let mut text = String::new();
    for word in words {
        let piece = word.get("text").and_then(Value::as_str).unwrap_or("");
        let join = word.get("join").and_then(Value::as_bool).unwrap_or(false);
        if !text.is_empty() && !join {
            text.push(' ');
        }
        text.push_str(piece);
    }
    text.trim().to_string()
}

fn pcm_bytes_to_f32(data: &[u8]) -> (Vec<f32>, i32) {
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
    (samples, max_abs)
}

fn c_err_to_string(buf: &[u8]) -> String {
    let end = buf.iter().position(|&b| b == 0).unwrap_or(buf.len());
    String::from_utf8_lossy(&buf[..end]).to_string()
}

pub struct TinyAsr {
    pub threads: u32,
    pub error: Option<String>,
    pub reason: String,
    api: Option<Api>,
    models: *mut c_void,
    live: *mut c_void,
    committed: Vec<Value>,
    partial: Vec<Value>,
    bias: String,
}

unsafe impl Send for TinyAsr {}

impl TinyAsr {
    pub fn new() -> Self {
        let threads = std::thread::available_parallelism()
            .map(|n| n.get() as u32)
            .unwrap_or(4)
            .clamp(1, 4);
        Self {
            threads,
            error: None,
            reason: "Not prepared yet".to_string(),
            api: None,
            models: ptr::null_mut(),
            live: ptr::null_mut(),
            committed: Vec::new(),
            partial: Vec::new(),
            bias: String::new(),
        }
    }

    pub fn ready(&self) -> bool {
        !self.models.is_null()
    }

    pub fn info(&self) -> Value {
        json!({
            "mode": "cpu",
            "threads": self.threads,
            "pack": PACK,
            "lang": LANG,
            "error": self.error,
            "reason": self.reason,
            "ready": self.ready(),
        })
    }

    pub fn prepare(&mut self, paths: &AppPaths) -> Result<Value, String> {
        if !self.models.is_null() {
            return Ok(self.info());
        }
        let Some(dll_dir) = paths.find_tinyasr_dir() else {
            self.error = Some("unavailable".into());
            self.reason = "Speech engine unavailable: tinyasr.dll is missing".into();
            return Err("unavailable".into());
        };
        let dll_path = dll_dir.join("tinyasr.dll");
        let model_root = if dll_dir.join(format!("{PACK}.tzf.gz")).is_file() {
            dll_dir.clone()
        } else if !paths.portable {
            PathBuf::from(r"C:\Users\Administrator\Workspace\tinyasr\models")
        } else {
            dll_dir.clone()
        };
        let asr_gz = model_root.join(format!("{PACK}.tzf.gz"));
        let vad_gz = model_root.join("silero_vad.onnx.gz");
        if !asr_gz.is_file() || !vad_gz.is_file() {
            self.error = Some("unavailable".into());
            self.reason = "Speech engine unavailable: English model files are missing".into();
            return Err("unavailable".into());
        }

        let unpack_dir = paths.tinyasr_unpack_dir(&dll_dir)?;
        let asr_path = gunzip(&asr_gz, &unpack_dir.join(format!("{PACK}.tzf")))?;
        let vad_path = gunzip(&vad_gz, &unpack_dir.join("silero_vad.onnx"))?;

        let api = unsafe { Api::load(&dll_path)? };
        let c_asr = CString::new(asr_path.to_str().ok_or("invalid asr path")?).map_err(|e| e.to_string())?;
        let c_vad = CString::new(vad_path.to_str().ok_or("invalid vad path")?).map_err(|e| e.to_string())?;
        let mut err = [0u8; 512];
        let models = unsafe {
            (api.load_file)(
                c_asr.as_ptr(),
                c_vad.as_ptr(),
                err.as_mut_ptr() as *mut c_char,
                err.len(),
            )
        };
        if models.is_null() {
            let msg = c_err_to_string(&err);
            self.error = Some("runtime_failure".into());
            self.reason = format!("Speech engine unavailable: {msg}");
            return Err("runtime_failure".into());
        }
        unsafe {
            (api.set_threads)(models, self.threads);
        }
        self.api = Some(api);
        self.models = models;
        self.error = None;
        self.reason = "TinyASR English on CPU. Language en, pack en-ru-uk.".to_string();
        Ok(self.info())
    }

    pub fn set_bias(&mut self, text: &str) {
        self.bias = text.to_string();
        self.apply_bias_live();
    }

    fn apply_bias_live(&self) {
        if self.live.is_null() {
            return;
        }
        let Some(ref api) = self.api else {
            return;
        };
        let c_bias = if self.bias.is_empty() {
            None
        } else {
            CString::new(self.bias.as_str()).ok()
        };
        let ptr = c_bias.as_ref().map(|s| s.as_ptr()).unwrap_or(ptr::null());
        unsafe {
            (api.session_set_context)(self.live, ptr, ptr::null(), ptr::null(), 0.0);
        }
    }

    fn apply_bias_file(&self, handle: *mut c_void) {
        if handle.is_null() || self.bias.is_empty() {
            return;
        }
        let Some(ref api) = self.api else {
            return;
        };
        if let Ok(c_bias) = CString::new(self.bias.as_str()) {
            unsafe {
                (api.file_set_context)(handle, c_bias.as_ptr(), ptr::null(), ptr::null(), 0.0);
            }
        }
    }

    pub fn live_active(&self) -> bool {
        !self.live.is_null()
    }

    pub fn live_text(&self) -> String {
        let mut all = Vec::with_capacity(self.committed.len() + self.partial.len());
        all.extend_from_slice(&self.committed);
        all.extend_from_slice(&self.partial);
        words_text(&all)
    }

    fn apply_live_json(&mut self, raw: *const c_char) {
        if raw.is_null() {
            return;
        }
        let Ok(text) = unsafe { CStr::from_ptr(raw) }.to_str() else {
            return;
        };
        if text.is_empty() {
            return;
        }
        let Ok(events) = serde_json::from_str::<Vec<Value>>(text) else {
            return;
        };
        for event in events {
            match event.get("type").and_then(Value::as_str) {
                Some("commit") => {
                    if let Some(arr) = event.get("words").and_then(Value::as_array) {
                        self.committed.extend(arr.iter().cloned());
                    }
                }
                Some("replace") => {
                    self.committed = event
                        .get("words")
                        .and_then(Value::as_array)
                        .cloned()
                        .unwrap_or_default();
                    self.partial.clear();
                }
                Some("partial") => {
                    self.partial.clear();
                    if let Some(open) = event.get("open").and_then(Value::as_array) {
                        self.partial.extend(open.iter().cloned());
                    }
                    if let Some(tail) = event.get("tail").and_then(Value::as_array) {
                        self.partial.extend(tail.iter().cloned());
                    }
                }
                _ => {}
            }
        }
    }

    pub fn begin_live(&mut self, paths: &AppPaths) -> Result<String, String> {
        self.prepare(paths)?;
        self.end_live();
        let api = self.api.as_ref().ok_or("unavailable")?;
        let lang = CString::new(LANG).unwrap();
        let mut err = [0u8; 512];
        let handle = unsafe {
            (api.session_new)(
                self.models,
                lang.as_ptr(),
                ptr::null(),
                4,
                0,
                err.as_mut_ptr() as *mut c_char,
                err.len(),
            )
        };
        if handle.is_null() {
            self.error = Some("runtime_failure".into());
            self.reason = format!("Speech engine unavailable: {}", c_err_to_string(&err));
            return Err("runtime_failure".into());
        }
        self.live = handle;
        self.committed.clear();
        self.partial.clear();
        self.apply_bias_live();
        Ok(self.live_text())
    }

    pub fn push_live(&mut self, pcm_bytes: &[u8]) -> String {
        if self.live.is_null() || pcm_bytes.len() < 2 {
            return self.live_text();
        }
        let even = pcm_bytes.len() - (pcm_bytes.len() % 2);
        let (samples, _) = pcm_bytes_to_f32(&pcm_bytes[..even]);
        let raw = if let Some(ref api) = self.api {
            unsafe { (api.session_push)(self.live, samples.as_ptr(), samples.len()) }
        } else {
            ptr::null()
        };
        self.apply_live_json(raw);
        self.live_text()
    }

    pub fn end_live(&mut self) {
        if !self.live.is_null() {
            if let Some(ref api) = self.api {
                unsafe {
                    (api.session_free)(self.live);
                }
            }
            self.live = ptr::null_mut();
        }
        self.partial.clear();
    }

    pub fn decode(&mut self, data: &[u8], paths: &AppPaths) -> Result<Value, String> {
        if data.len() < 6400 || data.len() % 2 != 0 {
            return Err("invalid audio".into());
        }
        let (samples, max_abs) = pcm_bytes_to_f32(data);
        if max_abs < 120 {
            return Err("no signal".into());
        }
        self.prepare(paths)?;
        let api = self.api.as_ref().ok_or("unavailable")?;
        let lang = CString::new(LANG).unwrap();
        let mut err = [0u8; 512];
        let started = Instant::now();
        let handle = unsafe {
            (api.file_new)(
                self.models,
                lang.as_ptr(),
                8,
                err.as_mut_ptr() as *mut c_char,
                err.len(),
            )
        };
        if handle.is_null() {
            self.error = Some("runtime_failure".into());
            self.reason = format!("Speech processing failed: {}", c_err_to_string(&err));
            return Err("runtime_failure".into());
        }
        self.apply_bias_file(handle);
        let mut pieces = Vec::new();
        unsafe {
            (api.file_push)(handle, samples.as_ptr(), samples.len());
            (api.file_finish)(handle);
            loop {
                let raw = (api.file_next)(handle);
                if raw.is_null() {
                    break;
                }
                if let Ok(chunk) = CStr::from_ptr(raw).to_str() {
                    if let Ok(words) = serde_json::from_str::<Vec<Value>>(chunk) {
                        let piece = words_text(&words);
                        if !piece.is_empty() {
                            pieces.push(piece);
                        }
                    }
                }
            }
            (api.file_free)(handle);
        }
        let text = finished_sentence(pieces.join(" ").trim());
        let elapsed_ms = started.elapsed().as_millis() as u64;
        if text.is_empty() {
            return Err("no_text".into());
        }
        Ok(json!({
            "text": text,
            "inference": elapsed_ms,
            "seconds": ((data.len() as f64 / 32000.0) * 100.0).round() / 100.0,
            "model": "tinyasr",
            "engine": {
                "model": "tinyasr",
                "backend": "cpu",
                "name": "TinyASR English",
                "id": Value::Null,
                "threads": self.threads,
                "pack": PACK,
            },
            "engine_reason": self.reason,
        }))
    }

    pub fn close(&mut self) {
        self.end_live();
        if !self.models.is_null() {
            if let Some(ref api) = self.api {
                unsafe {
                    (api.free)(self.models);
                }
            }
            self.models = ptr::null_mut();
        }
        self.api = None;
    }
}

impl Drop for TinyAsr {
    fn drop(&mut self) {
        self.close();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn live_tinyasr_decodes_voice_set_clip() {
        let zip_path = PathBuf::from(std::env::var_os("USERPROFILE").unwrap())
            .join("Documents")
            .join("Nova voice set.zip");
        if !zip_path.is_file() {
            println!("Skipping TinyASR live clip test (Nova voice set.zip missing)");
            return;
        }
        let mut archive = zip::ZipArchive::new(File::open(&zip_path).unwrap()).unwrap();
        let mut wav_bytes = Vec::new();
        std::io::Read::read_to_end(&mut archive.by_name("0.wav").unwrap(), &mut wav_bytes).unwrap();
        let pcm = extract_wav_pcm(&wav_bytes).unwrap();

        let paths = AppPaths::resolve(true).unwrap();
        let mut asr = TinyAsr::new();
        let res = asr.decode(&pcm, &paths).unwrap();
        let txt = res["text"].as_str().unwrap_or("");
        println!("TinyASR live clip 0: {} ms -> {:?}", res["inference"], txt);
        assert!(!txt.is_empty());
        asr.close();
    }

    pub fn extract_wav_pcm(wav: &[u8]) -> Result<Vec<u8>, String> {
        if wav.len() < 44 || &wav[0..4] != b"RIFF" || &wav[8..12] != b"WAVE" {
            return Err("not a wav".into());
        }
        let mut pos = 12usize;
        while pos + 8 <= wav.len() {
            let id = &wav[pos..pos + 4];
            let sz = u32::from_le_bytes(wav[pos + 4..pos + 8].try_into().unwrap()) as usize;
            pos += 8;
            if id == b"data" {
                let end = (pos + sz).min(wav.len());
                return Ok(wav[pos..end].to_vec());
            }
            pos = pos.saturating_add(sz + (sz % 2));
        }
        Err("no data chunk".into())
    }
}
