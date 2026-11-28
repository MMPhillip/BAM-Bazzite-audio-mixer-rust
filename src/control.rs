//! Bounded control-plane mailbox. Not intended for real-time audio callbacks.
use crate::{Bus, Mixer, Channel};
use std::collections::VecDeque;
use std::sync::{Mutex, Condvar};
use std::time::Duration;
#[derive(Clone, Debug)]
pub enum Command {
    Add(u64, String), Remove(u64), Assign(u64, String),
    Gain(u64, Bus, f32), Mute(u64, Bus, bool),
}
#[derive(Debug, PartialEq, Eq)]
pub enum SubmitError { Full, Closed, Invalid }
struct State { queue: VecDeque<Command>, closed: bool }
pub struct Mailbox { state: Mutex<State>, wake: Condvar, capacity: usize }
impl Mailbox {
    pub fn new(capacity: usize) -> Self {
        let capacity = capacity.max(1);
        Self { state: Mutex::new(State { queue: VecDeque::with_capacity(capacity), closed:false }), wake:Condvar::new(), capacity }
    }
    pub fn submit(&self, cmd: Command) -> Result<(), SubmitError> {
        if matches!(&cmd, Command::Gain(_,_,v) if !v.is_finite()) { return Err(SubmitError::Invalid); }
        let mut s=self.state.lock().unwrap();
        if s.closed { return Err(SubmitError::Closed); }
        if let Command::Gain(id,bus,_) = &cmd {
            if matches!(s.queue.back(), Some(Command::Gain(i,b,_)) if i==id && b==bus) {
                *s.queue.back_mut().unwrap()=cmd; return Ok(());
            }
        }
        if s.queue.len()>=self.capacity { return Err(SubmitError::Full); }
        s.queue.push_back(cmd); self.wake.notify_one(); Ok(())
    }
    pub fn receive(&self, timeout: Duration) -> Option<Command> {
        let s=self.state.lock().unwrap();
        let (mut s,_) = self.wake.wait_timeout_while(s,timeout,|s|s.queue.is_empty() && !s.closed).unwrap();
        s.queue.pop_front()
    }
    pub fn close(&self) { self.state.lock().unwrap().closed=true; self.wake.notify_all(); }
    pub fn finished(&self)->bool { let s=self.state.lock().unwrap(); s.closed && s.queue.is_empty() }
}
pub fn apply(m:&mut Mixer, cmd:Command)->bool {
    match cmd {
        Command::Add(id,name)=>m.add(id,Channel::new(name)),
        Command::Remove(id)=>{ let exists=m.channels.contains_key(&id); m.remove(id); exists },
        Command::Assign(id,app)=>m.assign(id,app),
        Command::Gain(id,bus,v)=>{ let ok=m.queue_gain(id,bus,v); m.flush(); ok },
        Command::Mute(id,bus,v)=>{ let exists=m.channels.contains_key(&id); m.mute(id,bus,v); exists },
    }
}
#[cfg(test)] mod tests {
    use super::*;
    #[test] fn bounded_and_coalesced(){ let q=Mailbox::new(1); for i in 0..100 { q.submit(Command::Gain(1,Bus::Monitor,i as f32/100.)).unwrap(); } assert_eq!(q.submit(Command::Remove(1)),Err(SubmitError::Full)); assert!(matches!(q.receive(Duration::ZERO),Some(Command::Gain(1,Bus::Monitor,v)) if v==0.99)); }
    #[test] fn barriers(){ let q=Mailbox::new(3); q.submit(Command::Gain(1,Bus::Monitor,0.1)).unwrap(); q.submit(Command::Remove(1)).unwrap(); q.submit(Command::Gain(1,Bus::Monitor,0.9)).unwrap(); assert!(matches!(q.receive(Duration::ZERO),Some(Command::Gain(_,_,v)) if v==0.1)); assert!(matches!(q.receive(Duration::ZERO),Some(Command::Remove(1)))); }
    #[test] fn close_drains(){ let q=Mailbox::new(2); q.submit(Command::Remove(1)).unwrap(); q.close(); assert_eq!(q.submit(Command::Remove(2)),Err(SubmitError::Closed)); assert!(!q.finished()); q.receive(Duration::ZERO); assert!(q.finished()); }
    #[test] fn model_dispatch(){ let mut m=Mixer::default(); assert!(apply(&mut m,Command::Add(1,"Music".into()))); assert!(apply(&mut m,Command::Assign(1,"player".into()))); assert!(apply(&mut m,Command::Gain(1,Bus::Stream,0.25))); assert_eq!(m.routes("player",Bus::Stream),vec![(1,0.25)]); assert_eq!(m.routes("player",Bus::Monitor),vec![(1,1.)]); }
}
