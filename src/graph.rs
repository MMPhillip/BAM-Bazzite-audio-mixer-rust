//! Resident registry metadata, updated only on registry events.
use std::collections::BTreeMap;
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Node { pub id: u32, pub name: String, pub class: String, pub application: String }
#[derive(Default)]
pub struct Graph { nodes: BTreeMap<u32, Node>, revision: u64 }
impl Graph {
    pub fn upsert(&mut self, node: Node) -> bool {
        if self.nodes.get(&node.id) == Some(&node) { return false; }
        self.nodes.insert(node.id, node); self.revision += 1; true
    }
    pub fn remove(&mut self, id: u32) -> bool {
        if self.nodes.remove(&id).is_none() { return false; }
        self.revision += 1; true
    }
    pub fn contains(&self, id: u32) -> bool { self.nodes.contains_key(&id) }
    pub fn revision(&self) -> u64 { self.revision }
    pub fn nodes(&self) -> impl Iterator<Item=&Node> { self.nodes.values() }
}
#[cfg(test)] mod tests {
    use super::*;
    fn node(id:u32)->Node { Node{id,name:"test".into(),class:"Audio/Sink".into(),application:String::new()} }
    #[test] fn duplicate_is_noop(){ let mut g=Graph::default(); assert!(g.upsert(node(1))); assert!(!g.upsert(node(1))); assert_eq!(g.revision(),1); }
    #[test] fn removal(){ let mut g=Graph::default(); g.upsert(node(1)); assert!(g.remove(1)); assert!(!g.remove(1)); assert_eq!(g.nodes().count(),0); }
    #[test] fn membership(){ let mut g=Graph::default(); assert!(!g.contains(7)); g.upsert(node(7)); assert!(g.contains(7)); g.remove(7); assert!(!g.contains(7)); }
    #[test] fn changed_metadata(){ let mut g=Graph::default(); g.upsert(node(1)); let mut n=node(1); n.name="new".into(); assert!(g.upsert(n)); assert_eq!(g.nodes().next().unwrap().name,"new"); }
}
