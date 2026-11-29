//! Lock-free peak handoff between an audio processing callback and the GTK
//! rendering thread. No allocations, mutexes, syscalls or IPC in publish().
use std::sync::atomic::{AtomicU32, Ordering};

/// Peak amplitude is shared as IEEE-754 bits. The renderer atomically drains
/// the maximum seen since the previous frame, never an old rolling average.
pub struct PeakMeter {
    peak_bits: AtomicU32,
    invalid_samples: AtomicU32,
}
impl Default for PeakMeter {
    fn default() -> Self {
        Self { peak_bits: AtomicU32::new(0), invalid_samples: AtomicU32::new(0) }
    }
}
impl PeakMeter {
    pub fn new() -> Self { Self::default() }

    /// Called from the PipeWire process callback with interleaved f32 PCM.
    /// Writes one atomic only, regardless of the number of samples.
    pub fn publish(&self, samples: &[f32]) {
        let mut peak = 0.0f32;
        for &sample in samples {
            if sample.is_finite() {
                peak = peak.max(sample.abs().min(1.0));
            } else {
                self.invalid_samples.fetch_add(1, Ordering::Relaxed);
            }
        }
        let new = peak.to_bits();
        let _ = self.peak_bits.fetch_max(new, Ordering::Relaxed);
    }

    /// Render thread: the maximum peak since the last call, normalized [0,1].
    pub fn drain(&self) -> f32 {
        f32::from_bits(self.peak_bits.swap(0, Ordering::AcqRel))
    }
    pub fn invalid_sample_count(&self) -> u32 {
        self.invalid_samples.load(Ordering::Relaxed)
    }
}

/// Render-thread-only display smoothing. Immediate attack; configurable decay.
/// Frame times are explicit so irregular scheduling doesn't distort decay.
#[derive(Debug, Clone)]
pub struct PeakDisplay { amplitude: f32 }
impl Default for PeakDisplay {
    fn default() -> Self { Self { amplitude: 0.0 } }
}
impl PeakDisplay {
    pub fn amplitude(&self) -> f32 { self.amplitude }
    pub fn update(&mut self, new_peak: f32, elapsed_seconds: f32, decay_db_per_second: f32) -> f32 {
        let peak = if new_peak.is_finite() {new_peak.clamp(0.,1.)} else {0.};
        let dt = if elapsed_seconds.is_finite(){elapsed_seconds.clamp(0.,1.)}else{0.};
        let decay = if decay_db_per_second.is_finite(){decay_db_per_second.clamp(0.,120.)}else{0.};
        let attenuation = 10f32.powf(-decay * dt / 20.);
        self.amplitude = (self.amplitude * attenuation).max(peak);
        self.amplitude
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn reflects_last_frame_immediately() {
        let meter=PeakMeter::new();
        meter.publish(&[0.2, -0.8, 0.3]);
        assert!((meter.drain()-0.8).abs()<0.00001);
        assert_eq!(meter.drain(),0.);
    }
    #[test] fn retains_maximum_across_publishes() {
        let meter=PeakMeter::new();
        meter.publish(&[0.9]);meter.publish(&[0.1]);
        assert!((meter.drain()-0.9).abs()<0.00001);
    }
    #[test] fn rejects_nonfinite_values() {
        let meter=PeakMeter::new();
        meter.publish(&[f32::NAN,f32::INFINITY,-1.8]);
        assert_eq!(meter.drain(),1.);
        assert_eq!(meter.invalid_sample_count(),2);
    }
    #[test] fn immediate_attack_and_decay() {
        let mut ui=PeakDisplay::default();
        assert_eq!(ui.update(0.75,0.016,40.),0.75);
        let next=ui.update(0.,0.1,20.);
        assert!(next < 0.75 && next > 0.);
        assert_eq!(ui.update(0.92,0.016,20.),0.92);
    }
    #[test] fn peak_not_equivalent_to_fader_value() {
        let meter=PeakMeter::new();
        meter.publish(&[0.0,0.0,0.0]);
        assert_eq!(meter.drain(),0.);
    }
}
