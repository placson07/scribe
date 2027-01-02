use crate::audio::{list_input_devices, AudioEngine};
use crate::cleanup::{clean, CleanupConfig};
use crate::controls::Controls;
use crate::dictionary::Dictionary;
use crate::hotkeys::HotkeyController;
use crate::paths::{atomic_write_bytes, debug_log, AppPaths};
use crate::storage::Store;
use crate::taglish::{self, DownloadState, TaglishEngine};
use crate::tinyasr::TinyAsr;
use crate::universal::{capture_target, deliver_universal, UniversalTarget};
use crate::update;
use serde_json::{json, Value};
use std::fs::{self, OpenOptions};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Instant, SystemTime, UNIX_EPOCH};
use windows::Win32::Foundation::HANDLE;
use windows::Win32::System::DataExchange::GetClipboardSequenceNumber;
use windows::Win32::System::Threading::WaitForSingleObject;

fn model_label(name: &str) -> &'static str {
    match name {
        "taglish" => "Taglish · Whisper large v3 turbo",
        "large" => "Taglish · Whisper large v3",
        _ => "English · TinyASR",
    }
}

fn is_whisper_model(name: &str) -> bool {
    matches!(name, "taglish" | "large")
}

fn now_secs() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

pub struct AppRuntime {
    pub paths: AppPaths,
    pub dl_state: Arc<Mutex<DownloadState>>,
    pub worker: Mutex<Worker>,
    wake_event: usize,
    recording: AtomicBool,
}

impl AppRuntime {
    pub fn new(paths: AppPaths) -> Result<Self, String> {
        let worker = Worker::new(paths.clone())?;
        let wake_event = worker.keys.wake_event();
        Ok(Self {
            paths,
            dl_state: Arc::new(Mutex::new(DownloadState::default())),
            worker: Mutex::new(worker),
            wake_event,
            recording: AtomicBool::new(false),
        })
    }

    pub fn dispatch(&self, cmd: &str) -> Result<String, String> {
        let t0 = Instant::now();
        // Wait for a hotkey signal (max 250 ms) while idle instead of burning CPU polling.
        if (cmd == "poll" || cmd == "draft-poll")
            && !self.recording.load(Ordering::Acquire)
            && self.wake_event != 0
        {
            unsafe {
                let _ = WaitForSingleObject(HANDLE(self.wake_event as *mut _), 250);
            }
        }
        // Fast lock-free paths that must never stall behind model loading or decoding.
        if let Some(msg) = cmd.strip_prefix("ui-log:") {
            let trimmed: String = msg.chars().take(180).collect();
            debug_log(&self.paths.profile_dir, &format!("ui: {trimmed}"));
            return Ok("{}".to_string());
        }
        if cmd == "speech-download-status" {
            let mut val = self.dl_state.lock().unwrap().to_json();
            val["workerMs"] = json!(t0.elapsed().as_millis() as u64);
            return Ok(val.to_string());
        }
        if cmd == "speech-download" || cmd.starts_with("speech-download:") {
            let offered = cmd.split_once(':').map(|x| x.1).unwrap_or("taglish");
            let mut val = match taglish::start_download(
                self.paths.clone(),
                offered,
                self.dl_state.clone(),
            ) {
                Ok(v) => v,
                Err(e) => json!({ "error": e }),
            };
            val["workerMs"] = json!(t0.elapsed().as_millis() as u64);
            return Ok(val.to_string());
        }

        let mut worker = self.worker.lock().map_err(|_| "worker lock poisoned".to_string())?;
        let mut val = match worker.command(cmd) {
            Ok(v) => v,
            Err(e) => json!({ "error": e }),
        };
        let is_active = worker.audio.active;
        let was_active = self.recording.swap(is_active, Ordering::Release);
        if was_active != is_active {
            worker.keys.signal_wake();
        }
        if let Some(obj) = val.as_object_mut() {
            obj.insert("workerMs".to_string(), json!(t0.elapsed().as_millis() as u64));
        }
        Ok(val.to_string())
    }
}

pub struct Worker {
    paths: AppPaths,
    store: Store,
    lexicon: Dictionary,
    cleanup_cfg: CleanupConfig,
    controls: Controls,
    audio: AudioEngine,
    keys: HotkeyController,
    asr: TinyAsr,
    taglish: TaglishEngine,
    current: Option<String>,
    universal_target: Option<UniversalTarget>,
    universal_target_record: Option<String>,
    last_sweep: Instant,
    last_poll_cmd: &'static str,
}

impl Worker {
    pub fn new(paths: AppPaths) -> Result<Self, String> {
        let store = Store::open(&paths.profile_dir)?;
        let lexicon = Dictionary::open(paths.profile_dir.join("dictionary.json"));
        let cleanup_cfg = CleanupConfig::open(&paths.profile_dir);
        let controls = Controls::open(&paths.profile_dir);
        let double_mode = controls.options.is_double_mode();
        let keys = HotkeyController::new(&paths.profile_dir, double_mode);
        let audio = AudioEngine::with_log_dir(Some(&paths.profile_dir));
        let asr = TinyAsr::new();
        let taglish = TaglishEngine::new();
        let w = Self {
            paths,
            store,
            lexicon,
            cleanup_cfg,
            controls,
            audio,
            keys,
            asr,
            taglish,
            current: None,
            universal_target: None,
            universal_target_record: None,
            last_sweep: Instant::now(),
            last_poll_cmd: "",
        };
        let model = w.speech_model();
        debug_log(
            &w.paths.profile_dir,
            &format!(
                "worker init: pid={} portable={} profile={} model={model} mode={} device='{}' native={} tinyasr={}",
                std::process::id(),
                w.paths.portable,
                w.paths.profile_name,
                w.controls.options.mode,
                w.controls.options.device,
                w.paths.find_native_dir().is_some(),
                w.paths.find_tinyasr_dir().is_some(),
            ),
        );
        Ok(w)
    }

    fn speech_model_path(&self) -> PathBuf {
        self.paths.profile_dir.join("speech-model.json")
    }

    fn speech_model(&self) -> String {
        let Ok(raw) = fs::read_to_string(self.speech_model_path()) else {
            return "tinyasr".to_string();
        };
        let Ok(val) = serde_json::from_str::<Value>(&raw) else {
            return "tinyasr".to_string();
        };
        match val.get("model").and_then(Value::as_str) {
            Some(m @ ("tinyasr" | "taglish" | "large")) => m.to_string(),
            _ => "tinyasr".to_string(),
        }
    }

    fn set_speech_model(&self, name: &str) -> Result<Value, String> {
        if !matches!(name, "tinyasr" | "taglish" | "large") {
            return Err("invalid speech model".into());
        }
        let bytes = serde_json::to_vec(&json!({ "model": name })).map_err(|e| e.to_string())?;
        atomic_write_bytes(&self.speech_model_path(), &bytes)?;
        Ok(json!({
            "model": name,
            "label": model_label(name),
        }))
    }

    fn cancel_target(&mut self) {
        self.universal_target = None;
        self.universal_target_record = None;
    }

    fn run_cleanup(&self, raw: &str, mode: Option<&str>, style: Option<&str>) -> crate::cleanup::CleanupResult {
        let use_warn = if mode.is_none() && style.is_none() {
            self.cleanup_cfg.warning.as_deref()
        } else {
            None
        };
        clean(
            raw,
            mode.unwrap_or(&self.cleanup_cfg.mode),
            style.unwrap_or(&self.cleanup_cfg.style),
            use_warn,
        )
    }

    fn stt_status(&mut self) -> Value {
        let chosen = self.speech_model();
        if is_whisper_model(&chosen) {
            let _ = self.taglish.select(&chosen);
            let info = self.taglish.info();
            return json!({
                "mode": chosen,
                "active": {
                    "backend": info["backend"],
                    "name": info["name"],
                    "id": Value::Null,
                    "threads": info["threads"],
                    "model": info["model"],
                },
                "hardware": {},
                "devices": [],
                "reason": model_label(&chosen),
                "engine_error": Value::Null,
                "blocked": false,
                "model": info["name"],
                "calibration": Value::Null,
            });
        }
        let info = self.asr.info();
        let active = if self.asr.ready() {
            json!({
                "backend": "cpu",
                "name": "TinyASR English",
                "id": Value::Null,
                "threads": info["threads"],
                "model": "tinyasr",
                "pack": info["pack"],
            })
        } else {
            Value::Null
        };
        json!({
            "mode": "cpu",
            "active": active,
            "hardware": {},
            "devices": [],
            "reason": info["reason"],
            "engine_error": info["error"],
            "blocked": false,
            "model": "TinyASR English",
            "calibration": Value::Null,
        })
    }

    fn load_engine(&mut self) -> Result<Value, String> {
        let t0 = Instant::now();
        let chosen = self.speech_model();
        debug_log(&self.paths.profile_dir, &format!("load start: model={chosen}"));
        if is_whisper_model(&chosen) {
            self.taglish.select(&chosen).map_err(|e| {
                debug_log(&self.paths.profile_dir, &format!("load err: model={chosen} err={e}"));
                e
            })?;
            self.taglish.prepare(&self.paths).map_err(|e| {
                debug_log(&self.paths.profile_dir, &format!("load err: model={chosen} err={e}"));
                e
            })?;
            let info = self.taglish.info();
            let backend = info["backend"].as_str().unwrap_or("cpu");
            let name = info["name"].as_str().unwrap_or("Whisper");
            let where_label = if backend == "vulkan" { "GPU" } else { "CPU" };
            debug_log(
                &self.paths.profile_dir,
                &format!(
                    "load ok: model={chosen} backend={backend} name='{name}' ms={}",
                    t0.elapsed().as_millis()
                ),
            );
            return Ok(json!({
                "device": name,
                "backend": backend,
                "reason": format!("Taglish. {name} on {where_label}."),
                "threads": info["threads"],
            }));
        }
        self.asr.prepare(&self.paths).map_err(|e| {
            debug_log(&self.paths.profile_dir, &format!("load err: model={chosen} err={e}"));
            e
        })?;
        debug_log(
            &self.paths.profile_dir,
            &format!("load ok: model=tinyasr backend=cpu ms={}", t0.elapsed().as_millis()),
        );
        Ok(json!({
            "device": "TinyASR English",
            "backend": "cpu",
            "reason": self.asr.reason,
            "threads": self.asr.threads,
        }))
    }

    fn transcribe_pcm(&mut self, data: &[u8]) -> Result<Value, String> {
        let chosen = self.speech_model();
        if is_whisper_model(&chosen) {
            self.taglish.select(&chosen)?;
            return self.taglish.decode(data, &self.paths);
        }
        self.asr.decode(data, &self.paths)
    }

    fn process_take(&mut self, uid: &str) -> Result<Value, String> {
        if !is_whisper_model(&self.speech_model()) {
            self.asr.prepare(&self.paths)?;
        }
        let gen = self.store.claim(uid)?;
        let res = (|| -> Result<Value, String> {
            let pcm_path = self.store.pcm_path(uid)?;
            let data = fs::read(&pcm_path).map_err(|e| format!("read pcm: {e}"))?;
            let mut result = self.transcribe_pcm(&data)?;
            let raw_text = result
                .get("text")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_string();
            if raw_text.trim().is_empty() {
                return Err("empty transcript".into());
            }
            let cleaned = self.run_cleanup(&raw_text, None, None);
            let engine_label = result.get("engine").map(|eng| {
                if eng.get("model").and_then(Value::as_str) == Some("tinyasr") {
                    format!(
                        "TinyASR / {} / en / CPU / {} threads",
                        eng.get("pack").and_then(Value::as_str).unwrap_or("en"),
                        eng.get("threads").and_then(Value::as_i64).unwrap_or(4)
                    )
                } else {
                    let name = eng.get("name").and_then(Value::as_str).unwrap_or("Whisper");
                    let backend = eng
                        .get("backend")
                        .and_then(Value::as_str)
                        .unwrap_or("cpu")
                        .to_uppercase();
                    let threads = eng.get("threads").and_then(Value::as_i64).unwrap_or(4);
                    format!("{name} Q8_0 / transcribe.cpp 0.6.0 / {backend} / {name} / {threads} threads")
                }
            });
            let audio_ms = ((data.len() as f64) / 32.0).round() as i64;
            let (final_text, unlink_ok) = self.store.commit(
                uid,
                gen,
                &raw_text,
                audio_ms,
                engine_label.as_deref(),
                &cleaned,
            )?;
            let meta = cleaned.metadata();
            result["text"] = Value::String(final_text);
            result["id"] = Value::String(uid.to_string());
            if !unlink_ok {
                result["audioCleanupPending"] = Value::Bool(true);
            }
            result["cleanupMs"] = meta["cleanup_ms"].clone();
            result["cleanup"] = meta;
            Ok(result)
        })();
        if let Err(ref err) = res {
            self.store.fail(uid, gen, err);
        }
        res
    }

    fn flush_live(&mut self) -> String {
        let new_pcm = self.audio.drain_to_file();
        if !self.asr.live_active() {
            return String::new();
        }
        if let Some(chunk) = self.audio.feed.next_chunk(&new_pcm, false) {
            return self.asr.push_live(&chunk);
        }
        self.asr.live_text()
    }

    fn start_take(&mut self) -> Result<Value, String> {
        if self.audio.active {
            return Err("Conflict".into());
        }
        self.keys.manual_start();
        let chosen_dev = self.controls.options.device.clone();
        let chosen_model = self.speech_model();
        let model_name = if is_whisper_model(&chosen_model) {
            model_label(&chosen_model)
        } else {
            "TinyASR English"
        };
        let uid = self.store.new_record(model_name)?;
        let pcm_path = self.store.pcm_path(&uid)?;
        let pcm_file = OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&pcm_path)
            .map_err(|e| {
                let _ = self.store.delete_record(&uid);
                let msg = format!("create pcm: {e}");
                debug_log(&self.paths.profile_dir, &format!("start err: {msg}"));
                msg
            })?;

        self.current = Some(uid.clone());
        self.asr.set_bias(&self.lexicon.context());

        let mic_fallback = match self.audio.start_take(&chosen_dev, pcm_file) {
            Ok(fb) => fb,
            Err(e) => {
                debug_log(
                    &self.paths.profile_dir,
                    &format!("start err: device='{chosen_dev}' err={e}"),
                );
                self.cancel_target();
                self.keys.flush();
                self.audio.stop_take();
                let _ = self.store.delete_record(&uid);
                let _ = self.store.cleanup_discarded_files();
                self.current = None;
                return Err(e);
            }
        };

        if !is_whisper_model(&chosen_model) {
            let _ = self.asr.begin_live(&self.paths);
            let _ = self.flush_live();
        }
        self.keys.set_tracking(true);
        self.controls.play_sound(true);
        debug_log(
            &self.paths.profile_dir,
            &format!("start ok: id={uid} model={chosen_model} device='{chosen_dev}' fallback={mic_fallback}"),
        );
        Ok(json!({
            "recording": true,
            "id": uid,
            "diagnostic": false,
            "micFallback": mic_fallback,
        }))
    }

    fn finish_take(&mut self) -> Result<Value, String> {
        self.keys.set_tracking(false);
        self.keys.flush();
        self.asr.end_live();
        self.audio.stop_take();
        self.controls.play_sound(false);

        let t0 = Instant::now();
        let write_err = self.audio.write_error();
        let uid = self.current.clone().ok_or_else(|| "Conflict".to_string())?;
        self.store.queue(&uid)?;
        if write_err {
            if let Ok(gen) = self.store.claim(&uid) {
                self.store.fail(&uid, gen, "Incomplete recording");
            }
            debug_log(&self.paths.profile_dir, &format!("finish err: id={uid} write_err=true"));
            return Err("Incomplete recording".into());
        }
        let res = self.process_take(&uid);
        match &res {
            Ok(v) => {
                let chars = v.get("text").and_then(Value::as_str).map(|s| s.chars().count()).unwrap_or(0);
                debug_log(
                    &self.paths.profile_dir,
                    &format!("finish ok: id={uid} chars={chars} ms={}", t0.elapsed().as_millis()),
                );
            }
            Err(e) => {
                debug_log(
                    &self.paths.profile_dir,
                    &format!("finish err: id={uid} ms={} err={e}", t0.elapsed().as_millis()),
                );
            }
        }
        res
    }

    fn command(&mut self, cmd: &str) -> Result<Value, String> {
        let is_poll = cmd == "poll" || cmd == "draft-poll";
        if !is_poll {
            self.paths.validate_profile_paths()?;
        }

        if self.last_sweep.elapsed().as_secs() > 60 && !self.audio.active {
            self.paths.validate_profile_paths()?;
            self.store.sweep();
            self.last_sweep = Instant::now();
        }

        if cmd == "status" {
            if self.audio.active {
                let uid = self.current.clone();
                self.audio.stop_take();
                self.keys.set_tracking(false);
                self.keys.flush();
                if let Some(ref id) = uid {
                    self.store.fail_recording(id, "Control connection interrupted · Audio may be incomplete");
                }
            } else if let Some(ref uid) = self.current {
                if self.store.status(uid).get("state").and_then(Value::as_str) == Some("recording") {
                    let _ = self.store.queue(uid);
                }
            }
            return Ok(match self.current.as_deref() {
                Some(uid) => self.store.status(uid),
                None => self.store.pending(),
            });
        }

        if cmd == "controls" || cmd == "refresh-devices" {
            return Ok(self.controls.to_json(list_input_devices()));
        }
        if let Some(raw) = cmd.strip_prefix("controls:") {
            if self.audio.active {
                return Err("Conflict".into());
            }
            let payload: Value = serde_json::from_str(raw).map_err(|e| e.to_string())?;
            self.audio.close_held();
            self.controls.save(&payload)?;
            self.keys.set_talk_mode(self.controls.options.is_double_mode());
            debug_log(
                &self.paths.profile_dir,
                &format!(
                    "controls saved: mode={} device='{}' pos={} size={} sounds={}",
                    self.controls.options.mode,
                    self.controls.options.device,
                    self.controls.options.position,
                    self.controls.options.size,
                    self.controls.options.sounds,
                ),
            );
            return Ok(self.controls.to_json(list_input_devices()));
        }

        if cmd == "cleanup-settings" {
            return Ok(self.cleanup_cfg.status());
        }
        if let Some(raw) = cmd.strip_prefix("cleanup-save:") {
            if self.audio.active {
                return Err("Conflict".into());
            }
            let payload: Value = serde_json::from_str(raw).map_err(|e| e.to_string())?;
            return self.cleanup_cfg.save(&payload);
        }
        if let Some(raw) = cmd.strip_prefix("cleanup-preview:") {
            let req: Value = serde_json::from_str(raw).map_err(|e| e.to_string())?;
            let text = req.get("text").and_then(Value::as_str).unwrap_or("");
            let mode = req.get("mode").and_then(Value::as_str);
            let style = req.get("style").and_then(Value::as_str);
            let res = self.run_cleanup(text, mode, style);
            let meta = res.metadata();
            return Ok(json!({
                "text": res.text,
                "cleanup": meta,
                "cleanupMs": res.cleanup_ms,
            }));
        }

        if cmd == "engine-status" {
            return Ok(self.stt_status());
        }

        if cmd == "speech-model" {
            let name = self.speech_model();
            let turbo_ok = self.paths.find_native_dir().is_some()
                && self
                    .paths
                    .find_model_file(taglish::model_spec("taglish")?.file)
                    .is_some();
            let large_ok = self
                .paths
                .find_model_file(taglish::model_spec("large")?.file)
                .is_some();
            return Ok(json!({
                "model": name,
                "label": model_label(&name),
                "available": {
                    "taglish": turbo_ok,
                    "large": large_ok,
                },
            }));
        }
        if cmd == "taglish-offer" || cmd.starts_with("taglish-offer:") {
            let offered = cmd.split_once(':').map(|x| x.1).unwrap_or("taglish");
            return taglish::offer(&self.paths, offered);
        }
        if let Some(chosen_name) = cmd.strip_prefix("speech-model:") {
            if self.audio.active {
                return Err("Conflict".into());
            }
            if is_whisper_model(chosen_name) {
                self.taglish.select(chosen_name)?;
                self.taglish.prepare(&self.paths)?;
            } else if chosen_name == "tinyasr" {
                self.taglish.close_model();
                self.asr.prepare(&self.paths)?;
            } else {
                return Err("invalid speech model".into());
            }
            return self.set_speech_model(chosen_name);
        }

        if cmd == "clear-pause" {
            self.keys.paused = false;
            return Ok(json!({}));
        }
        if cmd == "pause" || cmd == "resume" {
            if self.audio.active {
                return Err("Conflict".into());
            }
            return self.keys.pause(cmd == "pause");
        }
        if cmd == "settings" {
            let res = self.keys.configure(None)?;
            debug_log(
                &self.paths.profile_dir,
                &format!(
                    "settings: mode={} conflict={} hook_error={}",
                    self.controls.options.mode,
                    res.get("conflict").and_then(Value::as_bool).unwrap_or(false),
                    res.get("hook_error").and_then(Value::as_bool).unwrap_or(false),
                ),
            );
            return Ok(res);
        }
        if let Some(raw) = cmd.strip_prefix("save:") {
            if self.keys.paused {
                return Err("Conflict".into());
            }
            let payload: Value = serde_json::from_str(raw).map_err(|e| e.to_string())?;
            return self.keys.configure(Some(&payload));
        }

        if cmd == "poll" || cmd == "draft-poll" {
            let static_cmd = if cmd == "draft-poll" { "draft-poll" } else { "poll" };
            if self.last_poll_cmd != static_cmd {
                debug_log(
                    &self.paths.profile_dir,
                    &format!("poll-mode: {} -> {static_cmd}", self.last_poll_cmd),
                );
                self.last_poll_cmd = static_cmd;
            }
            if let Some(diag) = self.keys.take_double_diag() {
                debug_log(&self.paths.profile_dir, &format!("ctrl-up ({static_cmd}): {diag}"));
            }
            if self.audio.active && (self.audio.is_lost() || self.audio.write_error()) {
                let uid = self.current.clone();
                let lost = self.audio.is_lost();
                let werr = self.audio.write_error();
                self.audio.stop_take();
                self.asr.end_live();
                self.keys.set_tracking(false);
                self.keys.flush();
                self.cancel_target();
                if let Some(ref id) = uid {
                    self.store.fail_recording(id, "Mic interrupted · Audio may be incomplete");
                }
                debug_log(
                    &self.paths.profile_dir,
                    &format!("poll lost: lost={lost} write_err={werr}"),
                );
                return Ok(json!({
                    "event": "lost",
                    "reason": "Mic interrupted · Audio may be incomplete",
                    "level": 0,
                }));
            }
            let is_double = self.controls.options.is_double_mode();
            self.keys.set_talk_mode(is_double);
            let (event, trailing) = if self.keys.has_binding() || self.keys.paused || self.keys.is_tracking() {
                self.keys.poll(cmd == "draft-poll", is_double)
            } else {
                ("unbound", false)
            };
            let mut external = false;
            if event == "lost" {
                if self.audio.active {
                    let uid = self.current.clone();
                    self.audio.stop_take();
                    self.asr.end_live();
                    self.keys.set_tracking(false);
                    if let Some(ref id) = uid {
                        self.store.fail_recording(id, "Shortcut interrupted · Audio may be incomplete");
                    }
                }
                self.cancel_target();
                self.keys.flush();
                debug_log(&self.paths.profile_dir, "poll event: lost (shortcut)");
            } else if event == "cancel" {
                self.cancel_target();
                debug_log(&self.paths.profile_dir, "poll event: cancel");
            } else if matches!(event, "press" | "double")
                && !self.keys.is_tracking()
                && !self.audio.active
                && cmd != "draft-poll"
            {
                if let Some(ut) = capture_target(true) {
                    debug_log(
                        &self.paths.profile_dir,
                        &format!(
                            "poll event: {event} cmd={cmd} external=true target_exe='{}' target_cls='{}'",
                            ut.exe_name, ut.class_name
                        ),
                    );
                    self.universal_target = Some(ut);
                    self.universal_target_record = None;
                    external = true;
                } else {
                    debug_log(
                        &self.paths.profile_dir,
                        &format!("poll event: {event} cmd={cmd} external=false"),
                    );
                }
            } else if !event.is_empty() && event != "unbound" {
                debug_log(
                    &self.paths.profile_dir,
                    &format!(
                        "poll event: {event} cmd={cmd} tracking={} active={}",
                        self.keys.is_tracking(),
                        self.audio.active
                    ),
                );
            }
            let live = if self.audio.active {
                self.flush_live()
            } else {
                String::new()
            };
            let level = self.audio.peak();
            return Ok(json!({
                "event": event,
                "external": external,
                "trailing": trailing,
                "live": live,
                "level": level,
            }));
        }

        if cmd == "load" {
            return match self.load_engine() {
                Ok(v) => Ok(v),
                Err(code) => Ok(json!({
                    "device": "Unavailable",
                    "reason": self.asr.reason,
                    "operation_error": code,
                })),
            };
        }
        if cmd == "start" {
            return self.start_take();
        }
        if cmd == "external" {
            if self.universal_target.is_none() {
                return Err("no external target".into());
            }
            let res = self.start_take()?;
            self.universal_target_record = res.get("id").and_then(Value::as_str).map(str::to_string);
            return Ok(res);
        }
        if cmd == "finish" {
            return self.finish_take();
        }
        if cmd == "outside" {
            let ut = self.universal_target.take();
            let bound = self.universal_target_record.take();
            let mut result = self.finish_take()?;
            let Some(target) = ut else {
                result["delivery_state"] = Value::String("blocked".into());
                result["delivery_reason"] = Value::String("no_target".into());
                return Ok(result);
            };
            let rid = result.get("id").and_then(Value::as_str).unwrap_or("").to_string();
            if bound.as_deref() != Some(rid.as_str()) {
                result["delivery_state"] = Value::String("blocked".into());
                result["delivery_reason"] = Value::String("record_target_mismatch".into());
                return Ok(result);
            }
            let text = result.get("text").and_then(Value::as_str).unwrap_or("").to_string();
            let usage_stats = self.store.stats(&rid);
            let (state, reason) = deliver_universal(&mut self.store, &target, &rid, &text);
            debug_log(
                &self.paths.profile_dir,
                &format!(
                    "outside deliver: target_exe='{}' state={state} reason={reason}",
                    target.exe_name
                ),
            );
            result["delivery_state"] = Value::String(state.clone());
            result["delivery_reason"] = Value::String(reason);
            if state == "delivered" {
                result["delivered"] = Value::Bool(true);
                if let Some((words, audio_ms)) = usage_stats {
                    self.store.write_usage(words, audio_ms, &target.exe_name);
                } else {
                    self.store.note_usage(&rid, &target.exe_name);
                }
                if self.current.as_deref() == Some(rid.as_str()) {
                    self.current = None;
                }
            }
            return Ok(result);
        }
        if cmd == "discard" {
            debug_log(&self.paths.profile_dir, "discard");
            self.cancel_target();
            self.keys.set_tracking(false);
            self.keys.flush();
            self.asr.end_live();
            self.audio.stop_take();
            self.controls.play_sound(false);
            if let Some(uid) = self.current.take() {
                if !self.store.delete_record(&uid)? {
                    return Err("Conflict".into());
                }
                self.store.cleanup_discarded_files();
            }
            return Ok(json!({}));
        }
        if cmd == "defer" {
            self.current = None;
            return Ok(json!({}));
        }
        if cmd == "reset" {
            if self.audio.active {
                return Err("Conflict".into());
            }
            self.cancel_target();
            self.keys.set_tracking(false);
            self.keys.flush();
            return Ok(json!({}));
        }

        if let Some(raw) = cmd.strip_prefix("db:") {
            if self.audio.active {
                return Err("Conflict".into());
            }
            let req: Value = serde_json::from_str(raw).map_err(|e| e.to_string())?;
            let op = req.get("op").and_then(Value::as_str).unwrap_or("");
            let uid = req.get("id").and_then(Value::as_str).map(str::to_string);
            match op {
                "list" => return self.store.listing(),
                "read" => {
                    let id = uid.ok_or("missing id")?;
                    return Ok(json!({ "versions": self.store.read_versions(&id)? }));
                }
                "edit" => {
                    let id = uid.ok_or("missing id")?;
                    let rev = req.get("rev").and_then(Value::as_i64).ok_or("missing rev")?;
                    let text = req.get("text").and_then(Value::as_str).ok_or("missing text")?;
                    let versions = self.store.read_versions(&id)?;
                    let prev = versions
                        .first()
                        .and_then(|v| v.get("body").and_then(Value::as_str))
                        .unwrap_or("");
                    self.store.edit(&id, rev, text)?;
                    let added = self.lexicon.learn(prev, text)?;
                    if !added.is_empty() {
                        self.asr.set_bias(&self.lexicon.context());
                    }
                    return Ok(json!({ "added": added, "terms": self.lexicon.list() }));
                }
                "delete" => {
                    let id = uid.ok_or("missing id")?;
                    if !self.store.delete_record(&id)? {
                        return Err("Conflict".into());
                    }
                    if self.current.as_deref() == Some(id.as_str()) {
                        self.current = None;
                    }
                    return Ok(json!({ "cleanupPending": self.store.cleanup_discarded_files() }));
                }
                "days" => {
                    let days = req.get("days").and_then(Value::as_i64).ok_or("missing days")?;
                    self.store.set_retention(days)?;
                    return Ok(json!({}));
                }
                "ack" => {
                    let id = uid.ok_or("missing id")?;
                    self.store.ack(&id)?;
                    if self.current.as_deref() == Some(id.as_str()) {
                        self.current = None;
                    }
                    return Ok(json!({}));
                }
                "retry" => {
                    let id = uid.ok_or("missing id")?;
                    let st = self.store.status(&id);
                    let state = st.get("state").and_then(Value::as_str).unwrap_or("");
                    if !matches!(state, "queued" | "failed") {
                        return Err("Conflict".into());
                    }
                    self.current = Some(id.clone());
                    return self.process_take(&id);
                }
                "select" => {
                    let id = uid.ok_or("missing id")?;
                    let st = self.store.status(&id);
                    if matches!(
                        st.get("state").and_then(Value::as_str),
                        Some("queued" | "failed" | "held")
                    ) {
                        self.current = Some(id);
                    }
                    return Ok(st);
                }
                "delivery-status" => {
                    let id = uid.ok_or("missing id")?;
                    return Ok(self.store.delivery_status(&id));
                }
                "delivery-confirm" => {
                    let id = uid.ok_or("missing id")?;
                    let request = req.get("request").and_then(Value::as_str).ok_or("missing request")?;
                    let revision = req.get("revision").and_then(Value::as_i64).ok_or("missing revision")?;
                    let ack = req.get("acknowledged").and_then(Value::as_bool).unwrap_or(false);
                    if !self.store.confirm_delivered(&id, request, revision, ack)? {
                        return Err("Conflict".into());
                    }
                    if self.current.as_deref() == Some(id.as_str()) {
                        self.current = None;
                    }
                    return Ok(json!({}));
                }
                "delivery-discard" => {
                    let id = uid.ok_or("missing id")?;
                    let request = req.get("request").and_then(Value::as_str).ok_or("missing request")?;
                    let revision = req.get("revision").and_then(Value::as_i64).ok_or("missing revision")?;
                    let cur_rev = req
                        .get("current_revision")
                        .and_then(Value::as_i64)
                        .ok_or("missing current_revision")?;
                    let ack = req.get("acknowledged").and_then(Value::as_bool).unwrap_or(false);
                    if !self.store.discard_local(&id, request, revision, cur_rev, ack)? {
                        return Err("Conflict".into());
                    }
                    if self.current.as_deref() == Some(id.as_str()) {
                        self.current = None;
                    }
                    return Ok(json!({ "cleanupPending": self.store.cleanup_discarded_files() }));
                }
                _ => return Err("unknown db op".into()),
            }
        }

        if cmd == "dictionary" {
            return Ok(json!({ "terms": self.lexicon.list() }));
        }
        if let Some(raw) = cmd.strip_prefix("dictionary-add:") {
            let req: Value = serde_json::from_str(raw).map_err(|e| e.to_string())?;
            let text = req.get("text").and_then(Value::as_str).unwrap_or("");
            let added = self.lexicon.add_manual(text)?;
            self.asr.set_bias(&self.lexicon.context());
            return Ok(json!({ "added": added, "terms": self.lexicon.list() }));
        }
        if let Some(raw) = cmd.strip_prefix("dictionary-remove:") {
            let req: Value = serde_json::from_str(raw).map_err(|e| e.to_string())?;
            let text = req.get("text").and_then(Value::as_str).unwrap_or("");
            self.lexicon.remove(text)?;
            self.asr.set_bias(&self.lexicon.context());
            return Ok(json!({ "terms": self.lexicon.list() }));
        }
        if let Some(raw) = cmd.strip_prefix("dictionary-learn:") {
            let req: Value = serde_json::from_str(raw).map_err(|e| e.to_string())?;
            let orig = req.get("original").and_then(Value::as_str).unwrap_or("");
            let edited = req.get("edited").and_then(Value::as_str).unwrap_or("");
            let added = self.lexicon.learn(orig, edited)?;
            if !added.is_empty() {
                self.asr.set_bias(&self.lexicon.context());
            }
            return Ok(json!({ "added": added, "terms": self.lexicon.list() }));
        }

        if cmd == "seq" {
            let seq = unsafe { GetClipboardSequenceNumber() };
            return Ok(json!({ "seq": seq }));
        }
        if cmd == "update-check" {
            return Ok(update::check_for_update());
        }
        if cmd == "demo" || cmd == "mode" {
            return Ok(json!(false));
        }

        let _ = now_secs();
        Err(format!("unknown command: {cmd}"))
    }
}

impl Drop for Worker {
    fn drop(&mut self) {
        self.audio.stop_take();
        self.audio.close_held();
        self.asr.close();
        self.taglish.close_model();
    }
}
