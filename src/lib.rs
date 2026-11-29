//! Resident mixer state. No audio server operations are performed by this crate.
use std::collections::{BTreeMap, BTreeSet};
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum Bus { Monitor, Stream }
#[derive(Clone, Debug)]
pub struct Channel { pub name: String, pub gain: [f32;2], pub mute: [bool;2], pub members: BTreeSet<String> }
impl Channel {
    pub fn new(name: String) -> Self { Self { name, gain: [1.;2], mute: [false;2], members: BTreeSet::new() } }
}
#[derive(Default)]
pub struct Mixer { channels: BTreeMap<u64,Channel>, pending: BTreeMap<(u64,Bus),f32> }
impl Mixer {
    pub fn add(&mut self, id:u64, channel:Channel) -> bool {
        if self.channels.contains_key(&id) { return false; }
        self.channels.insert(id,channel); true
    }
    /// A channel with applications cannot disappear until they have been moved.
    pub fn remove(&mut self,id:u64) -> bool {
        if !self.channels.get(&id).is_some_and(|c| c.members.is_empty()) {
            return false;
        }
        self.channels.remove(&id);
        self.pending.retain(|(key,_),_| *key != id);
        true
    }
    /// A playback application belongs to exactly one user channel.
    /// Calling assign again is idempotent; moving it removes the previous owner.
    pub fn assign(&mut self,id:u64,app:String) -> bool {
        if app.trim().is_empty() || !self.channels.contains_key(&id) {return false;}
        for (&channel_id,channel) in self.channels.iter_mut() {
            if channel_id!=id {channel.members.remove(&app);}
        }
        self.channels.get_mut(&id).unwrap().members.insert(app);
        true
    }
    pub fn queue_gain(&mut self,id:u64,bus:Bus,gain:f32) -> bool {
        if !gain.is_finite() || !self.channels.contains_key(&id) { return false; }
        self.pending.insert((id,bus),gain.clamp(0.,1.)); true
    }
    pub fn flush(&mut self) {
        for ((id,bus),gain) in std::mem::take(&mut self.pending) {
            if let Some(c)=self.channels.get_mut(&id) { c.gain[bus as usize]=gain; }
        }
    }
    pub fn mute(&mut self,id:u64,bus:Bus,value:bool) { if let Some(c)=self.channels.get_mut(&id) { c.mute[bus as usize]=value; } }
    pub fn routes(&self,app:&str,bus:Bus) -> Vec<(u64,f32)> {
        self.channels.iter()
            .filter(|(_,c)| c.members.contains(app))
            .map(|(&id,c)| (id,if c.mute[bus as usize] {0.} else {c.gain[bus as usize]}))
            .collect()
    }
}
/// Future DSP contract: caller owns preallocated buffers. Implementations must avoid blocking and allocation in process.
pub trait Effect: Send { fn process(&mut self, samples:&mut [f32]); }
#[cfg(test)]
mod tests {
    use super::*;
    fn mixer()->Mixer {
        let mut m=Mixer::default();
        for id in 1..=2 { assert!(m.add(id,Channel::new(id.to_string()))); }
        assert!(m.assign(1,"app".into()));
        assert!(m.assign(2,"browser".into()));
        m
    }
    #[test]
    fn exclusive_assignment_moves_application() {
        let mut m=mixer();
        assert_eq!(m.routes("app",Bus::Monitor),vec![(1,1.)]);
        assert!(m.assign(2,"app".into()));
        assert_eq!(m.routes("app",Bus::Monitor),vec![(2,1.)]);
        assert!(m.assign(2,"app".into()));
        assert_eq!(m.routes("app",Bus::Monitor).len(),1);
    }
    #[test]
    fn coalesce_preserves_separate_busses(){
        let mut m=mixer();
        for i in 0..100 {
            assert!(m.queue_gain(1,Bus::Monitor,i as f32/100.));
        }
        assert_eq!(m.pending.len(),1);
        m.flush();
        assert_eq!(m.routes("app",Bus::Monitor)[0].1,0.99);
        assert_eq!(m.routes("app",Bus::Stream)[0].1,1.);
    }
    #[test]
    fn mute_is_independent(){
        let mut m=mixer();
        m.mute(1,Bus::Stream,true);
        assert_eq!(m.routes("app",Bus::Stream)[0].1,0.);
        assert_eq!(m.routes("app",Bus::Monitor)[0].1,1.);
    }
    #[test]
    fn invalid_gain_or_app_rejected(){
        let mut m=mixer();
        assert!(!m.queue_gain(1,Bus::Monitor,f32::NAN));
        assert!(!m.queue_gain(3,Bus::Monitor,1.));
        assert!(!m.assign(3,"app".into()));
        assert!(!m.assign(1," ".into()));
    }
    #[test]
    fn populated_channel_cannot_be_deleted(){
        let mut m=mixer();
        m.queue_gain(1,Bus::Monitor,0.);
        assert!(!m.remove(1));
        assert!(m.assign(2,"app".into()));
        assert!(m.remove(1));
        m.flush();
        assert_eq!(m.routes("app",Bus::Monitor),vec![(2,1.)]);
    }
}

pub mod control;
pub mod graph;
pub mod device;
pub mod engine;
pub mod ipc;

#[cfg(feature = "native")]
pub mod native;

pub mod recovery;

#[cfg(feature="pulse")]
pub mod pulse;

#[cfg(feature="pulse")]
pub mod pulse_ipc;

/// Native channel identity and application assignment.
pub mod channel_registry;

/// Lock-free real PCM peak metering for native PipeWire processing.
pub mod peak_meter;

/// Declarative channel-to-PipeWire graph reconciliation; no I/O.
pub mod routing;

/// Verified routing executor contract; live backend adapter remains pending.
pub mod route_executor;

/// Native lock-free fader targets for per-channel Monitor/Stream buses.
pub mod realtime_gain;

/// Preallocated native per-channel Monitor/Stream audio state.
pub mod channel_audio;

/// Durable Rust channel registry snapshots (control/storage thread only).
pub mod channel_storage;

/// Rust coordinator for transactional application assignment.
pub mod channel_coordinator;

/// Native, client-owned PipeWire virtual outputs (feature-gated).
#[cfg(feature = "native")]
pub mod native_sinks;

/// Direct PipeWire metadata routing hints, verified asynchronously by graph observation.
#[cfg(feature = "native")]
pub mod native_target;

/// Link-level readback for verified native stream routing.
pub mod link_state;

/// Event-driven native channel graph reconciliation (no metadata writes).
pub mod native_channel_plan;

/// Saved GTK4 channel/master settings, independent of live audio routing.
pub mod ui_state;
