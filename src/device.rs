//! Control-plane device requests. Submission is not confirmation.
use std::collections::BTreeMap;
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Change { Volume(f32), Mute(bool) }
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
enum Field { Volume, Mute }
impl Change { fn field(self)->Field { match self { Self::Volume(_)=>Field::Volume, Self::Mute(_)=>Field::Mute } } }
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Request { pub node:u32, pub generation:u64, pub sequence:u64, pub change:Change }
#[derive(Default)]
pub struct DeviceControl { nodes:BTreeMap<u32,u64>, pending:BTreeMap<(u32,Field),Request>, sequence:u64 }
impl DeviceControl {
    pub fn register(&mut self,node:u32,generation:u64) { self.remove(node); self.nodes.insert(node,generation); }
    pub fn remove(&mut self,node:u32) { self.nodes.remove(&node); self.pending.retain(|(id,_),_| *id!=node); }
    pub fn request(&mut self,node:u32,change:Change)->Option<Request> {
        let generation=*self.nodes.get(&node)?;
        if matches!(change,Change::Volume(v) if !v.is_finite() || !(0.0..=1.0).contains(&v)) { return None; }
        self.sequence=self.sequence.checked_add(1)?;
        let r=Request{node,generation,sequence:self.sequence,change};
        self.pending.insert((node,change.field()),r); Some(r)
    }
    pub fn complete(&mut self,r:Request)->bool {
        let key=(r.node,r.change.field());
        if self.pending.get(&key)!=Some(&r) { return false; }
        self.pending.remove(&key); true
    }
    pub fn pending_count(&self)->usize { self.pending.len() }
}
#[cfg(test)] mod tests {
 use super::*;
 #[test] fn stale_completion(){let mut c=DeviceControl::default();c.register(1,1);let a=c.request(1,Change::Volume(0.1)).unwrap();let b=c.request(1,Change::Volume(0.2)).unwrap();assert!(!c.complete(a));assert!(c.complete(b));}
 #[test] fn reused_id(){let mut c=DeviceControl::default();c.register(1,1);let a=c.request(1,Change::Mute(true)).unwrap();c.register(1,2);assert!(!c.complete(a));assert_eq!(c.pending_count(),0);}
 #[test] fn validation(){let mut c=DeviceControl::default();assert!(c.request(1,Change::Mute(true)).is_none());c.register(1,1);assert!(c.request(1,Change::Volume(f32::NAN)).is_none());assert!(c.request(1,Change::Volume(1.1)).is_none());}
 #[test] fn independent_fields(){let mut c=DeviceControl::default();c.register(1,1);c.request(1,Change::Mute(true));c.request(1,Change::Volume(0.2));assert_eq!(c.pending_count(),2);}
}
