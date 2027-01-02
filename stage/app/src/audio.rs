use crate::paths::debug_log;
use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{Device, SampleFormat, Stream, StreamConfig};
use std::collections::{HashSet, VecDeque};
use std::fs::File;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicU8, Ordering};
use std::sync::{mpsc, Arc, Mutex};
use std::time::Instant;

const TARGET_RATE: u32 = 16_000;
const RING_MAX_BYTES: usize = 16_000 * 2 * 2; // 2 seconds pre-roll
const PREROLL_TAKE_BYTES: usize = 16_000; // 0.5 seconds seeded into take

struct Resampler {
    in_rate: f64,
    out_rate: f64,
    step: f64,
    phase: f64,
    prev: f32,
    have_prev: bool,
    acc: f32,
    acc_count: usize,
}

impl Resampler {
    fn new(in_rate: u32, out_rate: u32) -> Self {
        let ir = in_rate.max(1) as f64;
        let or = out_rate.max(1) as f64;
        Self {
            in_rate: ir,
            out_rate: or,
            step: ir / or,
            phase: 0.0,
            prev: 0.0,
            have_prev: false,
            acc: 0.0,
            acc_count: 0,
        }
    }

    /// Converts mono f32 samples at `in_rate` into 16 kHz i16 LE bytes.
    fn push_mono(&mut self, samples: &[f32], out_bytes: &mut Vec<u8>) {
        if samples.is_empty() {
            return;
        }
        if (self.in_rate - self.out_rate).abs() < 0.5 {
            for &s in samples {
                let v = (s.clamp(-1.0, 1.0) * 32767.0).round() as i16;
                out_bytes.extend_from_slice(&v.to_le_bytes());
            }
            return;
        }
        let use_box = self.step > 1.5;
        if use_box {
            // Simple box-average anti-aliasing filter + fractional phase accumulator.
            for &s in samples {
                self.acc += s;
                self.acc_count += 1;
                self.phase += 1.0;
                if self.phase >= self.step {
                    self.phase -= self.step;
                    let avg = self.acc / (self.acc_count as f32);
                    let v = (avg.clamp(-1.0, 1.0) * 32767.0).round() as i16;
                    out_bytes.extend_from_slice(&v.to_le_bytes());
                    self.acc = 0.0;
                    self.acc_count = 0;
                }
            }
        } else {
            // Linear interpolation for upsampling or mild rate changes.
            for &s in samples {
                if !self.have_prev {
                    self.prev = s;
                    self.have_prev = true;
                }
                while self.phase < 1.0 {
                    let y = self.prev + (s - self.prev) * (self.phase as f32);
                    let v = (y.clamp(-1.0, 1.0) * 32767.0).round() as i16;
                    out_bytes.extend_from_slice(&v.to_le_bytes());
                    self.phase += self.step;
                }
                self.phase -= 1.0;
                self.prev = s;
            }
        }
    }
}

fn calc_peak(pcm_le: &[u8]) -> u8 {
    let mut max_abs = 0i32;
    let mut i = 0;
    while i + 1 < pcm_le.len() {
        let s = i16::from_le_bytes([pcm_le[i], pcm_le[i + 1]]) as i32;
        let a = s.abs();
        if a > max_abs {
            max_abs = a;
        }
        i += 20; // stride 10 samples matching Python [::10]
    }
    (max_abs / 118).min(100) as u8
}

fn mono_from_f32(data: &[f32], ch: usize, buf: &mut Vec<f32>) {
    buf.clear();
    for frame in data.chunks_exact(ch) {
        let sum: f32 = frame.iter().copied().sum();
        buf.push(sum / ch as f32);
    }
}

fn mono_from_i16(data: &[i16], ch: usize, buf: &mut Vec<f32>) {
    buf.clear();
    for frame in data.chunks_exact(ch) {
        let sum: f32 = frame.iter().map(|&x| x as f32 / 32768.0).sum();
        buf.push(sum / ch as f32);
    }
}

fn mono_from_u16(data: &[u16], ch: usize, buf: &mut Vec<f32>) {
    buf.clear();
    for frame in data.chunks_exact(ch) {
        let sum: f32 = frame.iter().map(|&x| (x as f32 - 32768.0) / 32768.0).sum();
        buf.push(sum / ch as f32);
    }
}

fn mono_from_i32(data: &[i32], ch: usize, buf: &mut Vec<f32>) {
    buf.clear();
    for frame in data.chunks_exact(ch) {
        let sum: f32 = frame.iter().map(|&x| x as f32 / 2_147_483_648.0).sum();
        buf.push(sum / ch as f32);
    }
}

fn pcm_rms(blob: &[u8]) -> f64 {
    let count = blob.len() / 2;
    if count == 0 {
        return 0.0;
    }
    let mut total = 0f64;
    for chunk in blob[..count * 2].chunks_exact(2) {
        let s = i16::from_le_bytes([chunk[0], chunk[1]]) as f64;
        total += s * s;
    }
    (total / count as f64).sqrt()
}

pub fn list_input_devices() -> Vec<String> {
    let host = cpal::default_host();
    let Ok(devices) = host.input_devices() else {
        return Vec::new();
    };
    let mut seen = HashSet::new();
    let mut out = Vec::new();
    for dev in devices {
        if let Ok(name) = dev.name() {
            let clean = name.trim().to_string();
            if !clean.is_empty() && seen.insert(clean.clone()) {
                out.push(clean);
            }
        }
    }
    out
}

fn resolve_device(saved_name: &str) -> Result<(Device, bool), String> {
    let host = cpal::default_host();
    let trimmed = saved_name.trim();
    if !trimmed.is_empty() {
        // Match exact name first, or strip legacy " · DirectSound" / " · MME" suffix.
        let base_saved = trimmed
            .strip_suffix(" · DirectSound")
            .or_else(|| trimmed.strip_suffix(" · MME"))
            .unwrap_or(trimmed);
        if let Ok(devices) = host.input_devices() {
            for dev in devices {
                if let Ok(name) = dev.name() {
                    if name == trimmed || name.eq_ignore_ascii_case(base_saved) {
                        return Ok((dev, false));
                    }
                }
            }
        }
        // Saved mic unplugged: fall back to Windows default.
        let def = host
            .default_input_device()
            .ok_or_else(|| "No microphone available".to_string())?;
        return Ok((def, true));
    }
    let def = host
        .default_input_device()
        .ok_or_else(|| "No microphone available".to_string())?;
    Ok((def, false))
}

struct SharedState {
    epoch: Instant,
    profile_dir: Mutex<Option<PathBuf>>,
    capturing: AtomicBool,
    stream_error: AtomicBool,
    write_error: AtomicBool,
    peak: AtomicU8,
    bytes_written: AtomicU64,
    last_frame_ms: AtomicU64,
    ring: Mutex<VecDeque<u8>>,
    tx: Mutex<Option<mpsc::Sender<Vec<u8>>>>,
}

impl SharedState {
    fn new(profile_dir: Option<PathBuf>) -> Self {
        Self {
            epoch: Instant::now(),
            profile_dir: Mutex::new(profile_dir),
            capturing: AtomicBool::new(false),
            stream_error: AtomicBool::new(false),
            write_error: AtomicBool::new(false),
            peak: AtomicU8::new(0),
            bytes_written: AtomicU64::new(0),
            last_frame_ms: AtomicU64::new(0),
            ring: Mutex::new(VecDeque::with_capacity(RING_MAX_BYTES)),
            tx: Mutex::new(None),
        }
    }

    fn log(&self, msg: &str) {
        if let Ok(g) = self.profile_dir.lock() {
            if let Some(ref p) = *g {
                debug_log(p, msg);
            }
        }
    }

    fn now_ms(&self) -> u64 {
        self.epoch.elapsed().as_millis() as u64
    }

    fn on_pcm(&self, chunk: Vec<u8>) {
        if chunk.is_empty() {
            return;
        }
        self.last_frame_ms.store(self.now_ms(), Ordering::Relaxed);
        self.peak.store(calc_peak(&chunk), Ordering::Relaxed);
        if self.capturing.load(Ordering::Acquire) {
            if let Ok(guard) = self.tx.lock() {
                if let Some(ref tx) = *guard {
                    let _ = tx.send(chunk);
                    return;
                }
            }
        }
        if let Ok(mut ring) = self.ring.lock() {
            for b in chunk {
                ring.push_back(b);
            }
            while ring.len() > RING_MAX_BYTES {
                ring.pop_front();
            }
        }
    }
}

pub struct LiveFeedState {
    pub take_pcm: Vec<u8>,
    pub fed_at: usize,
    pub heard_speech: bool,
}

impl LiveFeedState {
    pub fn new() -> Self {
        Self {
            take_pcm: Vec::new(),
            fed_at: 0,
            heard_speech: false,
        }
    }

    pub fn reset(&mut self) {
        self.take_pcm.clear();
        self.fed_at = 0;
        self.heard_speech = false;
    }

    /// Returns PCM chunk to push to TinyASR live session once speech onset passes RMS >= 350.
    pub fn next_chunk(&mut self, new_pcm: &[u8], final_flush: bool) -> Option<Vec<u8>> {
        if !new_pcm.is_empty() {
            self.take_pcm.extend_from_slice(new_pcm);
        }
        if !self.heard_speech {
            let window = 640usize;
            let mut hits = 0usize;
            let mut onset = None;
            let mut index = 0usize;
            while index + window <= self.take_pcm.len() {
                if pcm_rms(&self.take_pcm[index..index + window]) >= 350.0 {
                    hits += 1;
                    if hits >= 2 {
                        onset = Some(index.saturating_sub(window));
                        break;
                    }
                } else {
                    hits = 0;
                }
                index += window;
            }
            let chunk = match onset {
                None if !final_flush => return None,
                None => self.take_pcm[self.fed_at..].to_vec(),
                Some(pos) => {
                    self.heard_speech = true;
                    let start = pos.saturating_sub(16_000);
                    self.take_pcm[start..].to_vec()
                }
            };
            self.fed_at = self.take_pcm.len();
            return if chunk.is_empty() { None } else { Some(chunk) };
        }
        if self.take_pcm.len() > self.fed_at {
            let chunk = self.take_pcm[self.fed_at..].to_vec();
            self.fed_at = self.take_pcm.len();
            return Some(chunk);
        }
        None
    }
}

enum AudioCmd {
    Ensure {
        saved_device: String,
        reply: mpsc::Sender<Result<bool, String>>,
    },
    Close,
    Shutdown,
}

fn build_and_play_stream(
    saved_device: &str,
    shared: &Arc<SharedState>,
) -> Result<(Stream, String, bool), String> {
    let (device, fallback) = resolve_device(saved_device)?;
    let dev_name = device.name().unwrap_or_default();
    shared.stream_error.store(false, Ordering::Relaxed);

    let default_cfg = device
        .default_input_config()
        .map_err(|e| {
            let msg = format!("default_input_config({dev_name}): {e}");
            shared.log(&format!("mic error: {msg}"));
            msg
        })?;
    let channels = default_cfg.channels().max(1) as usize;
    let sample_rate = default_cfg.sample_rate().0;
    let config: StreamConfig = default_cfg.config();
    let sample_format = default_cfg.sample_format();
    shared.log(&format!(
        "mic open: requested='{saved_device}' resolved='{dev_name}' fallback={fallback} sr={sample_rate} ch={channels} fmt={sample_format:?}"
    ));

    let shared_err = shared.clone();
    let err_fn = move |err: cpal::StreamError| {
        shared_err.stream_error.store(true, Ordering::Relaxed);
        shared_err.log(&format!("mic stream error: {err}"));
    };

    let stream = match sample_format {
        SampleFormat::F32 => {
            let shared = shared.clone();
            let mut resampler = Resampler::new(sample_rate, TARGET_RATE);
            let mut mono = Vec::with_capacity(1024);
            device.build_input_stream(
                &config,
                move |data: &[f32], _| {
                    mono_from_f32(data, channels, &mut mono);
                    let mut out = Vec::with_capacity(mono.len() * 2);
                    resampler.push_mono(&mono, &mut out);
                    shared.on_pcm(out);
                },
                err_fn,
                None,
            )
        }
        SampleFormat::I16 => {
            let shared = shared.clone();
            let mut resampler = Resampler::new(sample_rate, TARGET_RATE);
            let mut mono = Vec::with_capacity(1024);
            device.build_input_stream(
                &config,
                move |data: &[i16], _| {
                    mono_from_i16(data, channels, &mut mono);
                    let mut out = Vec::with_capacity(mono.len() * 2);
                    resampler.push_mono(&mono, &mut out);
                    shared.on_pcm(out);
                },
                err_fn,
                None,
            )
        }
        SampleFormat::U16 => {
            let shared = shared.clone();
            let mut resampler = Resampler::new(sample_rate, TARGET_RATE);
            let mut mono = Vec::with_capacity(1024);
            device.build_input_stream(
                &config,
                move |data: &[u16], _| {
                    mono_from_u16(data, channels, &mut mono);
                    let mut out = Vec::with_capacity(mono.len() * 2);
                    resampler.push_mono(&mono, &mut out);
                    shared.on_pcm(out);
                },
                err_fn,
                None,
            )
        }
        SampleFormat::I32 => {
            let shared = shared.clone();
            let mut resampler = Resampler::new(sample_rate, TARGET_RATE);
            let mut mono = Vec::with_capacity(1024);
            device.build_input_stream(
                &config,
                move |data: &[i32], _| {
                    mono_from_i32(data, channels, &mut mono);
                    let mut out = Vec::with_capacity(mono.len() * 2);
                    resampler.push_mono(&mono, &mut out);
                    shared.on_pcm(out);
                },
                err_fn,
                None,
            )
        }
        other => return Err(format!("unsupported mic format: {other:?}")),
    }
    .map_err(|e| {
        let msg = format!("build_input_stream({dev_name}): {e}");
        shared.log(&format!("mic error: {msg}"));
        msg
    })?;

    stream.play().map_err(|e| {
        let msg = format!("stream.play({dev_name}): {e}");
        shared.log(&format!("mic error: {msg}"));
        msg
    })?;
    shared
        .last_frame_ms
        .store(shared.now_ms(), Ordering::Relaxed);
    Ok((stream, dev_name, fallback))
}

pub struct AudioEngine {
    cmd_tx: mpsc::Sender<AudioCmd>,
    owner_join: Option<std::thread::JoinHandle<()>>,
    shared: Arc<SharedState>,
    rx: Option<mpsc::Receiver<Vec<u8>>>,
    out_file: Option<File>,
    pub active: bool,
    pub feed: LiveFeedState,
}

impl AudioEngine {
    pub fn new() -> Self {
        Self::with_log_dir(None)
    }

    pub fn with_log_dir(profile_dir: Option<&Path>) -> Self {
        let shared = Arc::new(SharedState::new(profile_dir.map(Path::to_path_buf)));
        let shared_thread = shared.clone();
        let (cmd_tx, cmd_rx) = mpsc::channel::<AudioCmd>();
        let owner_join = std::thread::spawn(move || {
            let mut held_stream: Option<Stream> = None;
            let mut held_device_name: Option<String> = None;
            while let Ok(cmd) = cmd_rx.recv() {
                match cmd {
                    AudioCmd::Ensure { saved_device, reply } => {
                        let res = (|| -> Result<bool, String> {
                            let (dev, fallback) = resolve_device(&saved_device)?;
                            let dev_name = dev.name().unwrap_or_default();
                            drop(dev);
                            if held_stream.is_some()
                                && held_device_name.as_deref() == Some(dev_name.as_str())
                                && !shared_thread.stream_error.load(Ordering::Relaxed)
                            {
                                return Ok(fallback);
                            }
                            drop(held_stream.take());
                            held_device_name = None;
                            let (stream, name, fb) =
                                build_and_play_stream(&saved_device, &shared_thread)?;
                            held_stream = Some(stream);
                            held_device_name = Some(name);
                            Ok(fb)
                        })();
                        let _ = reply.send(res);
                    }
                    AudioCmd::Close => {
                        drop(held_stream.take());
                        held_device_name = None;
                    }
                    AudioCmd::Shutdown => {
                        drop(held_stream.take());
                        break;
                    }
                }
            }
        });
        Self {
            cmd_tx,
            owner_join: Some(owner_join),
            shared,
            rx: None,
            out_file: None,
            active: false,
            feed: LiveFeedState::new(),
        }
    }

    pub fn close_held(&mut self) {
        let _ = self.cmd_tx.send(AudioCmd::Close);
    }

    fn ensure_stream(&mut self, saved_device: &str) -> Result<bool, String> {
        let (tx, rx) = mpsc::channel();
        self.cmd_tx
            .send(AudioCmd::Ensure {
                saved_device: saved_device.to_string(),
                reply: tx,
            })
            .map_err(|_| "audio thread stopped".to_string())?;
        rx.recv().map_err(|_| "audio reply dropped".to_string())?
    }

    pub fn start_take(&mut self, saved_device: &str, pcm_file: File) -> Result<bool, String> {
        let fallback = self.ensure_stream(saved_device)?;
        let (tx, rx) = mpsc::channel();
        // Seed take with up to 0.5 s of pre-roll audio.
        let preroll = {
            let mut ring = self.shared.ring.lock().unwrap();
            let len = ring.len();
            let take = len.min(PREROLL_TAKE_BYTES);
            let mut bytes = Vec::with_capacity(take);
            for b in ring.iter().skip(len - take) {
                bytes.push(*b);
            }
            ring.clear();
            bytes
        };
        if !preroll.is_empty() {
            let _ = tx.send(preroll);
        }
        *self.shared.tx.lock().unwrap() = Some(tx);
        self.rx = Some(rx);
        self.out_file = Some(pcm_file);
        self.shared.write_error.store(false, Ordering::Relaxed);
        self.shared.peak.store(0, Ordering::Relaxed);
        self.shared.bytes_written.store(0, Ordering::Relaxed);
        self.shared
            .last_frame_ms
            .store(self.shared.now_ms(), Ordering::Relaxed);
        self.feed.reset();
        self.shared.capturing.store(true, Ordering::Release);
        self.active = true;
        Ok(fallback)
    }

    pub fn drain_to_file(&mut self) -> Vec<u8> {
        let mut combined = Vec::new();
        if let Some(ref rx) = self.rx {
            while let Ok(chunk) = rx.try_recv() {
                combined.extend_from_slice(&chunk);
            }
        }
        if !combined.is_empty() {
            if let Some(ref mut f) = self.out_file {
                if f.write_all(&combined).is_err() {
                    self.shared.write_error.store(true, Ordering::Relaxed);
                } else {
                    self.shared
                        .bytes_written
                        .fetch_add(combined.len() as u64, Ordering::Relaxed);
                }
            }
        }
        combined
    }

    pub fn stop_take(&mut self) {
        let was_active = self.active;
        let peak = self.shared.peak.load(Ordering::Relaxed);
        let lost = self.is_lost();
        let stream_err = self.shared.stream_error.load(Ordering::Relaxed);
        self.shared.capturing.store(false, Ordering::Release);
        self.drain_to_file();
        *self.shared.tx.lock().unwrap() = None;
        self.drain_to_file();
        self.rx = None;
        if let Some(mut f) = self.out_file.take() {
            let _ = f.flush();
            let _ = f.sync_all();
        }
        if was_active {
            let bytes = self.shared.bytes_written.load(Ordering::Relaxed);
            let werr = self.shared.write_error.load(Ordering::Relaxed);
            self.shared.log(&format!(
                "mic stop: bytes={bytes} peak={peak} lost={lost} stream_err={stream_err} write_err={werr}"
            ));
        }
        self.active = false;
        self.feed.reset();
    }

    pub fn peak(&self) -> u8 {
        if self.active {
            self.shared.peak.load(Ordering::Relaxed)
        } else {
            0
        }
    }

    pub fn write_error(&self) -> bool {
        self.shared.write_error.load(Ordering::Relaxed)
    }

    pub fn is_lost(&self) -> bool {
        if !self.active {
            return false;
        }
        if self.shared.stream_error.load(Ordering::Relaxed) {
            return true;
        }
        let now = self.shared.now_ms();
        let last = self.shared.last_frame_ms.load(Ordering::Relaxed);
        now.saturating_sub(last) > 2_500
    }
}

impl Drop for AudioEngine {
    fn drop(&mut self) {
        self.stop_take();
        let _ = self.cmd_tx.send(AudioCmd::Shutdown);
        if let Some(handle) = self.owner_join.take() {
            let _ = handle.join();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resamples_48k_to_16k_and_gates_silence() {
        let mut r = Resampler::new(48_000, 16_000);
        let input = vec![0.25f32; 48_000];
        let mut out = Vec::new();
        r.push_mono(&input, &mut out);
        let samples = out.len() / 2;
        assert!((samples as i32 - 16_000).abs() <= 2, "got {samples}");

        let mut feed = LiveFeedState::new();
        assert!(feed.next_chunk(&vec![0u8; 3200], false).is_none());
        let mut loud = Vec::new();
        for _ in 0..800 {
            loud.extend_from_slice(&1000i16.to_le_bytes());
        }
        assert!(feed.next_chunk(&loud, false).is_some());
    }

    #[test]
    fn live_diag_cpal_rapoo_and_default() {
        let devs = list_input_devices();
        println!("AUDIO devices ({}): {devs:?}", devs.len());
        let tmp_dir = std::env::temp_dir().join(format!("scribe-audio-diag-{}", std::process::id()));
        let _ = std::fs::create_dir_all(&tmp_dir);

        for target in ["Microphone (rapoo camera)", ""] {
            let label = if target.is_empty() { "<default>" } else { target };
            match resolve_device(target) {
                Ok((dev, fb)) => {
                    let name = dev.name().unwrap_or_default();
                    let cfg = dev.default_input_config().map(|c| {
                        format!("sr={} ch={} fmt={:?}", c.sample_rate().0, c.channels(), c.sample_format())
                    });
                    println!("AUDIO resolve '{label}' -> name='{name}' fallback={fb} cfg={cfg:?}");
                }
                Err(e) => println!("AUDIO resolve '{label}' ERR: {e}"),
            }

            let pcm_path = tmp_dir.join(if target.is_empty() { "default.pcm" } else { "rapoo.pcm" });
            let f = std::fs::File::create(&pcm_path).unwrap();
            let mut eng = AudioEngine::new();
            match eng.start_take(target, f) {
                Ok(fb) => {
                    let mut total_bytes = 0usize;
                    let mut max_peak = 0u8;
                    for _ in 0..24 {
                        std::thread::sleep(std::time::Duration::from_millis(25));
                        total_bytes += eng.drain_to_file().len();
                        max_peak = max_peak.max(eng.peak());
                    }
                    let lost = eng.is_lost();
                    let werr = eng.write_error();
                    let serr = eng.shared.stream_error.load(Ordering::Relaxed);
                    eng.stop_take();
                    let raw = std::fs::read(&pcm_path).unwrap_or_default();
                    let rms = pcm_rms(&raw);
                    println!(
                        "AUDIO capture '{label}': fb={fb} drained={total_bytes} file_bytes={} peak={max_peak} rms={rms:.2} lost={lost} stream_err={serr} write_err={werr}",
                        raw.len()
                    );
                }
                Err(e) => {
                    println!("AUDIO start_take '{label}' ERR: {e}");
                }
            }
        }
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }
}
