//! Single-owner control engine. Backend events must be delivered on its owner thread.
use crate::{Mixer, control::{self, Command}, graph::{Graph, Node}, device::{DeviceControl, Change, Request}};
#[derive(Default)]
pub struct Engine {
    mixer: Mixer,
    graph: Graph,
    devices: DeviceControl,
    generation: u64,
}
impl Engine {
    pub fn mixer(&self) -> &Mixer { &self.mixer }
    pub fn graph(&self) -> &Graph { &self.graph }
    pub fn command(&mut self, command: Command) -> bool { control::apply(&mut self.mixer, command) }
    pub fn upsert(&mut self, node: Node) -> bool {
        let id = node.id;
        let exists = self.graph.nodes().any(|n| n.id == id);
        if !exists {
            self.generation = self.generation.checked_add(1).expect("generation exhausted");
            self.devices.register(id, self.generation);
        }
        self.graph.upsert(node)
    }
    pub fn remove(&mut self, id: u32) -> bool {
        self.devices.remove(id);
        self.graph.remove(id)
    }
    pub fn disconnected(&mut self) {
        self.graph = Graph::default();
        self.devices = DeviceControl::default();
    }
    pub fn request(&mut self, id: u32, change: Change) -> Option<Request> { self.devices.request(id, change) }
    pub fn retire(&mut self, request: Request) -> bool { self.devices.complete(request) }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn node() -> Node { Node { id: 1, name: "sink".into(), class: "Audio/Sink".into(), application: String::new() } }
    #[test] fn metadata_keeps_request() { let mut e=Engine::default(); e.upsert(node()); let r=e.request(1,Change::Mute(true)).unwrap(); let mut n=node(); n.name="updated".into(); e.upsert(n); assert!(e.retire(r)); }
    #[test] fn removal_invalidates() { let mut e=Engine::default(); e.upsert(node()); let r=e.request(1,Change::Mute(true)).unwrap(); e.remove(1); e.upsert(node()); assert!(!e.retire(r)); }
    #[test] fn reconnect_preserves_mixer() { let mut e=Engine::default(); e.command(Command::Add(1,"Music".into())); e.command(Command::Assign(1,"app".into())); e.upsert(node()); let r=e.request(1,Change::Mute(true)).unwrap(); e.disconnected(); assert!(e.request(1,Change::Mute(true)).is_none()); e.upsert(node()); let next=e.request(1,Change::Mute(true)).unwrap(); assert!(!e.retire(r)); assert!(e.retire(next)); assert_eq!(e.mixer().routes("app",crate::Bus::Monitor),vec![(1,1.)]); }
}
