//! Preallocated per-channel audio state. Owned by Rust, with no Python mediation.
//! UI/control thread owns ChannelRuntime; realtime callbacks hold cloned Arcs
//! obtained BEFORE processing starts. No registry lookup or allocations in callback.
use crate::{peak_meter::PeakMeter,realtime_gain::ChannelGains};
use std::{collections::BTreeMap,sync::Arc};

#[derive(Default)]
pub struct ChannelSignal {
    pub gain:ChannelGains,
    pub monitor_peak:PeakMeter,
    pub stream_peak:PeakMeter,
}
impl ChannelSignal {
    /// Processing callback: operates on preallocated interleaved PCM in-place.
    /// A different gain is applied per bus, with each meter reading the actual
    /// post-fader output (not the user-visible fader position).
    pub fn process_monitor(&self,pcm:&mut [f32]) {
        let gain=self.gain.monitor.effective_gain();
        for sample in pcm.iter_mut() { *sample *= gain; }
        self.monitor_peak.publish(pcm);
    }
    pub fn process_stream(&self,pcm:&mut [f32]) {
        let gain=self.gain.stream.effective_gain();
        for sample in pcm.iter_mut() { *sample *= gain; }
        self.stream_peak.publish(pcm);
    }
}
#[derive(Default)]
pub struct ChannelRuntime {
    channels:BTreeMap<u64,Arc<ChannelSignal>>,
}
impl ChannelRuntime {
    pub fn add(&mut self,id:u64)->Option<Arc<ChannelSignal>> {
        if self.channels.contains_key(&id) {return None;}
        let signal=Arc::new(ChannelSignal::default());
        self.channels.insert(id,signal.clone());
        Some(signal)
    }
    pub fn get(&self,id:u64)->Option<Arc<ChannelSignal>> {self.channels.get(&id).cloned()}
    /// Removes the control-plane association. Existing process callbacks can
    /// complete safely because they retain their own Arc. Executor is
    /// responsible for stopping PipeWire streams before releasing the last Arc.
    pub fn remove(&mut self,id:u64)->bool {self.channels.remove(&id).is_some()}
    pub fn len(&self)->usize {self.channels.len()}
    pub fn is_empty(&self)->bool {self.channels.is_empty()}
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn channels_independent_and_separate_busses() {
        let mut runtime=ChannelRuntime::default();
        let a=runtime.add(1).unwrap();
        let b=runtime.add(2).unwrap();
        a.gain.monitor.set_gain(0.5).unwrap();
        a.gain.stream.set_gain(0.25).unwrap();
        let mut monitor=[1.,-0.8,0.2];
        let mut stream=[1.,-0.8,0.2];
        a.process_monitor(&mut monitor);
        a.process_stream(&mut stream);
        assert_eq!(monitor,[0.5,-0.4,0.1]);
        assert_eq!(stream,[0.25,-0.2,0.05]);
        assert_eq!(a.monitor_peak.drain(),0.5);
        assert_eq!(a.stream_peak.drain(),0.25);
        assert_eq!(b.gain.monitor.effective_gain(),1.0);
        assert_eq!(b.gain.stream.effective_gain(),1.0);
    }
    #[test] fn mute_keeps_other_bus_running() {
        let mut runtime=ChannelRuntime::default();
        let signal=runtime.add(12).unwrap();
        signal.gain.stream.set_mute(true);
        let mut monitor=[0.5,-0.25];
        let mut stream=monitor;
        signal.process_monitor(&mut monitor);
        signal.process_stream(&mut stream);
        assert_eq!(stream,[0.,0.]);
        assert_eq!(monitor,[0.5,-0.25]);
        assert_eq!(signal.stream_peak.drain(),0.);
        assert_eq!(signal.monitor_peak.drain(),0.5);
    }
    #[test] fn deleting_channel_preserves_live_callback_memory() {
        let mut runtime=ChannelRuntime::default();
        let signal=runtime.add(12).unwrap();
        assert!(runtime.remove(12));
        assert!(runtime.get(12).is_none());
        let mut samples=[0.75];
        signal.process_monitor(&mut samples);
        assert_eq!(samples,[0.75]);
    }
    #[test] fn cannot_overwrite_existing_channel() {
        let mut runtime=ChannelRuntime::default();
        assert!(runtime.add(1).is_some());
        assert!(runtime.add(1).is_none());
        assert_eq!(runtime.len(),1);
    }
}
