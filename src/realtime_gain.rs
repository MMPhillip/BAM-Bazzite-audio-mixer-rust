//! Realtime fader targets. UI/control thread publishes gain/mute via atomics;
//! DSP callback reads them without lock, IPC, disk writes or allocation.
use std::sync::atomic::{AtomicU32,AtomicBool,Ordering};
pub struct BusGain {
    gain_bits: AtomicU32,
    muted: AtomicBool,
}
impl Default for BusGain {
    fn default()->Self {Self{gain_bits:AtomicU32::new(1.0f32.to_bits()),muted:AtomicBool::new(false)}}
}
impl BusGain {
    pub fn set_gain(&self, gain:f32)->Result<(), &'static str> {
        if !gain.is_finite() {return Err("non-finite gain")}
        self.gain_bits.store(gain.clamp(0.,1.).to_bits(),Ordering::Release);
        Ok(())
    }
    pub fn set_mute(&self,mute:bool) {self.muted.store(mute,Ordering::Release);}
    pub fn snapshot(&self)->(f32,bool) {
        let gain=f32::from_bits(self.gain_bits.load(Ordering::Acquire));
        let mute=self.muted.load(Ordering::Acquire);
        (gain,mute)
    }
    pub fn effective_gain(&self)->f32 {
        let (gain,mute)=self.snapshot();
        if mute {0.0} else {gain}
    }
}
#[derive(Default)]
pub struct ChannelGains {
    pub monitor:BusGain,
    pub stream:BusGain,
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn writes_are_visible_without_flush() {
        let x=ChannelGains::default();
        x.monitor.set_gain(0.37).unwrap();
        assert!((x.monitor.effective_gain()-0.37).abs()<0.00001);
        assert_eq!(x.stream.effective_gain(),1.0);
    }
    #[test] fn independent_mute() {
        let x=ChannelGains::default();
        x.stream.set_mute(true);
        assert_eq!(x.stream.effective_gain(),0.);
        assert_eq!(x.monitor.effective_gain(),1.);
    }
    #[test] fn rejected_nan_preserves_previous_gain() {
        let x=BusGain::default();
        x.set_gain(0.4).unwrap();
        assert!(x.set_gain(f32::NAN).is_err());
        assert!((x.effective_gain()-0.4).abs()<0.00001);
    }
    #[test] fn concurrent_access_is_safe() {
        let gain=std::sync::Arc::new(BusGain::default());
        let writer=std::sync::Arc::clone(&gain);
        let thread=std::thread::spawn(move || {
            for i in 0..10000 {writer.set_gain(i as f32/10000.).unwrap();}
        });
        for _ in 0..10000 {let value=gain.effective_gain();assert!((0.0..=1.0).contains(&value));}
        thread.join().unwrap();
    }
}
