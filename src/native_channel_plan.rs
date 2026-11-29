//! Event-driven channel target reconciliation. Pure Rust, no server calls.
//! The PipeWire control thread owns this state and provides observations.
//! An intent is not proof of routing; only server-observed links confirm it.
use crate::channel_registry::Registry;
use crate::link_state::{Link,LinkState,ObserveError};
use std::collections::{BTreeMap,BTreeSet};

#[derive(Clone,Debug,PartialEq,Eq)]
pub struct ObservedStream {
    pub node_id:u32,
    pub generation:u64,
    pub application:String,
}
#[derive(Clone,Debug,PartialEq,Eq)]
pub struct RouteIntent {
    pub node_id:u32,
    pub generation:u64,
    pub destination:String,
}
pub struct NativeChannelPlan {
    registry:Registry,
    links:LinkState,
    streams:BTreeMap<u32,ObservedStream>,
    owned_sinks:BTreeMap<String,u32>,
    submitted:BTreeMap<u32,RouteIntent>,
    confirmed:BTreeSet<u32>,
}
impl NativeChannelPlan {
    pub fn new(registry:Registry)->Self {
        Self {registry,links:LinkState::default(),streams:BTreeMap::new(),
            owned_sinks:BTreeMap::new(),submitted:BTreeMap::new(),
            confirmed:BTreeSet::new()}
    }
    pub fn registry(&self)->&Registry {&self.registry}
    /// Called only after the sink is independently observed in PipeWire with
    /// media.class Audio/Sink and is associated with our own client/session.
    /// The caller must perform the ownership check; naming alone is insufficient.
    pub fn observe_owned_sink(&mut self,id:u32,name:&str)->Result<(),ObserveError> {
        if !self.registry.channels().any(|c|c.sink_name==name){
            return Err(ObserveError::DuplicateSinkName(name.to_string()));
        }
        self.links.observe_sink(name.to_string(),id)?;
        self.owned_sinks.insert(name.to_string(),id);
        Ok(())
    }
    /// Called on an authenticated Stream/Output/Audio registry event.
    pub fn observe_stream(&mut self,stream:ObservedStream) {
        if self.streams.get(&stream.node_id)==Some(&stream){return;}
        self.submitted.remove(&stream.node_id);
        self.confirmed.remove(&stream.node_id);
        self.streams.insert(stream.node_id,stream);
    }
    pub fn observe_link(&mut self,link:Link) { self.links.observe_link(link); }
    pub fn remove_global(&mut self,id:u32) {
        self.links.remove_link(id);
        self.links.remove_node_links(id);
        self.links.remove_sink(id);
        // One virtual channel disappearing must not erase unrelated channels.
        let missing:Vec<String>=self.owned_sinks.iter()
            .filter(|(_,observed_id)|**observed_id==id)
            .map(|(name,_)|name.clone()).collect();
        self.owned_sinks.retain(|_,observed_id|*observed_id!=id);
        self.submitted.retain(|_,intent|!missing.contains(&intent.destination));
        self.streams.remove(&id);
        self.submitted.remove(&id);
        self.confirmed.remove(&id);
    }
    pub fn link_removed(&mut self,id:u32) {self.links.remove_link(id);}
    /// Produce intents but do NOT record as sent. A missing metadata proxy or
    /// failed send must leave the intent retryable.
    pub fn reconcile(&mut self)->Vec<RouteIntent> {
        let mut intents=Vec::new();
        for stream in self.streams.values() {
            let Some(owner)=self.registry.owner(&stream.application) else {continue;};
            let Some(channel)=self.registry.channel(owner) else {continue;};
            if !self.owned_sinks.contains_key(&channel.sink_name){continue;}
            let destination=&channel.sink_name;
            if self.links.confirms(stream.node_id,destination) {
                self.confirmed.insert(stream.node_id);
                continue;
            }
            if self.confirmed.remove(&stream.node_id) {
                // A previously confirmed route was removed/replaced.
                // Reconciliation is allowed to submit a fresh command.
                self.submitted.remove(&stream.node_id);
            }
            // Wait for WirePlumber's initial link before moving a fresh
            // stream, preventing a race with session-manager auto-routing.
            if !self.links.has_output_links(stream.node_id) {continue;}
            if self.submitted.get(&stream.node_id).is_some_and(|sent|
                sent.generation==stream.generation && sent.destination==*destination) {
                continue;
            }
            intents.push(RouteIntent{
                node_id:stream.node_id,
                generation:stream.generation,
                destination:destination.clone(),
            });
        }
        intents
    }
    /// Called only if metadata.set_property was attempted on the same stable
    /// live generation. A request never counts as verified delivery.
    pub fn mark_submitted(&mut self,intent:RouteIntent)->bool {
        let Some(stream)=self.streams.get(&intent.node_id) else {return false;};
        if stream.generation!=intent.generation {return false;}
        if self.registry.owner(&stream.application)
            .and_then(|id|self.registry.channel(id))
            .is_none_or(|channel|channel.sink_name!=intent.destination) {return false;}
        if !self.owned_sinks.contains_key(&intent.destination){return false;}
        self.submitted.insert(intent.node_id,intent);
        true
    }
    pub fn verified(&self,node_id:u32)->bool {self.confirmed.contains(&node_id)}
    pub fn is_known_stream(&self,node_id:u32)->bool {self.streams.contains_key(&node_id)}
    pub fn clear_pending(&mut self) {
        self.submitted.clear();
        self.confirmed.clear();
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn config()->NativeChannelPlan {
        let mut r=Registry::new();
        let a=r.create("Música").unwrap();
        let b=r.create("Navegador").unwrap();
        r.assign(a,"vlc").unwrap();
        r.assign(b,"zen").unwrap();
        let mut c=NativeChannelPlan::new(r);
        c.observe_owned_sink(20,"BAM_channel_0000000000000001").unwrap();
        c.observe_owned_sink(21,"BAM_channel_0000000000000002").unwrap();
        c
    }
    #[test] fn stream_restart_requires_new_intent_without_reassigning_app(){
        let mut c=config();
        c.observe_stream(ObservedStream{node_id:42,generation:10,application:"vlc".into()});
        assert!(c.reconcile().is_empty());
        c.observe_link(Link{id:89,output_node:42,input_node:21});
        let intent=c.reconcile().pop().unwrap();
        assert_eq!(intent.destination,"BAM_channel_0000000000000001");
        assert!(c.mark_submitted(intent));
        assert!(c.reconcile().is_empty());
        c.link_removed(89);
        c.observe_link(Link{id:90,output_node:42,input_node:20});
        assert!(c.reconcile().is_empty());
        assert!(c.verified(42));
        c.remove_global(42);
        c.observe_stream(ObservedStream{node_id:43,generation:11,application:"vlc".into()});
        assert!(c.reconcile().is_empty());
        c.observe_link(Link{id:91,output_node:43,input_node:21});
        assert_eq!(c.reconcile().len(),1);
        assert!(!c.verified(43));
    }
    #[test] fn wrong_destination_never_confirms(){
        let mut c=config();
        c.observe_stream(ObservedStream{node_id:42,generation:1,application:"vlc".into()});
        c.observe_link(Link{id:90,output_node:42,input_node:21});
        assert!(!c.verified(42));
        let intent=c.reconcile().pop().unwrap();
        assert!(c.mark_submitted(intent));
        assert!(!c.verified(42));
        c.link_removed(90);
        c.observe_link(Link{id:91,output_node:42,input_node:20});
        c.reconcile();
        assert!(c.verified(42));
    }
    #[test] fn unknown_application_never_gets_a_route(){
        let mut c=config();
        c.observe_stream(ObservedStream{node_id:55,generation:1,application:"discord".into()});
        assert!(c.reconcile().is_empty());
    }
    #[test] fn refused_send_can_be_retried(){
        let mut c=config();
        c.observe_stream(ObservedStream{node_id:42,generation:1,application:"vlc".into()});
        c.observe_link(Link{id:89,output_node:42,input_node:21});
        let first=c.reconcile();
        assert_eq!(c.reconcile(),first);
        c.mark_submitted(first[0].clone());
        assert!(c.reconcile().is_empty());
    }
    #[test] fn generation_reuse_invalidates_prior_submission(){
        let mut c=config();
        c.observe_stream(ObservedStream{node_id:42,generation:1,application:"vlc".into()});
        c.observe_link(Link{id:89,output_node:42,input_node:21});
        let old=c.reconcile().pop().unwrap();
        c.mark_submitted(old.clone());
        c.observe_stream(ObservedStream{node_id:42,generation:2,application:"zen".into()});
        c.link_removed(89);
        c.observe_link(Link{id:90,output_node:42,input_node:20});
        assert!(!c.mark_submitted(old));
        assert_eq!(c.reconcile()[0].destination,"BAM_channel_0000000000000002");
    }
    #[test] fn disconnected_sink_blocks_transfer(){
        let mut c=config();
        c.observe_stream(ObservedStream{node_id:42,generation:1,application:"vlc".into()});
        c.remove_global(20);
        assert!(c.reconcile().is_empty());
    }
    #[test] fn lost_link_reopens_request(){
        let mut c=config();
        c.observe_stream(ObservedStream{node_id:42,generation:1,application:"vlc".into()});
        c.observe_link(Link{id:89,output_node:42,input_node:21});
        let intent=c.reconcile().pop().unwrap();
        c.mark_submitted(intent.clone());
        c.link_removed(89);
        c.observe_link(Link{id:90,output_node:42,input_node:20});
        c.reconcile();
        assert!(c.verified(42));
        c.link_removed(90);
        c.observe_link(Link{id:91,output_node:42,input_node:21});
        assert_eq!(c.reconcile(),vec![intent]);
    }
}