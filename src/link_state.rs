//! Native PipeWire route confirmation from observed link topology.
//! This read-only state is updated from registry events, not periodic pactl.
//! Stereo/multichannel links may include several ports between two nodes;
//! they still represent one destination. Mixed destinations are ambiguous.
use std::collections::{BTreeMap,BTreeSet};

#[derive(Clone,Debug,PartialEq,Eq)]
pub struct Link {
    pub id:u32,
    pub output_node:u32,
    pub input_node:u32,
}
#[derive(Clone,Debug,PartialEq,Eq)]
pub enum ObserveError {
    AmbiguousRoute(u32),
    DuplicateSinkName(String),
    ReusedSinkNode(u32),
}
#[derive(Default)]
pub struct LinkState {
    links:BTreeMap<u32,Link>,
    sinks:BTreeMap<String,u32>,
    revision:u64,
}
impl LinkState {
    pub fn revision(&self)->u64 {self.revision}
    pub fn observe_link(&mut self,link:Link)->bool {
        if self.links.get(&link.id)==Some(&link) {return false;}
        self.links.insert(link.id,link);
        self.revision=self.revision.saturating_add(1);
        true
    }
    pub fn remove_link(&mut self,id:u32)->bool {
        if self.links.remove(&id).is_none() {return false;}
        self.revision=self.revision.saturating_add(1);
        true
    }
    /// A removed node invalidates ALL its link observations immediately.
    /// The server may reuse its numeric ID before separate Link.remove events
    /// arrive, so a new stream must never inherit old readback confirmation.
    pub fn remove_node_links(&mut self,node_id:u32)->usize {
        let before=self.links.len();
        self.links.retain(|_,link|link.output_node!=node_id && link.input_node!=node_id);
        let removed=before-self.links.len();
        if removed>0 {self.revision=self.revision.saturating_add(1);}
        removed
    }
    /// Register only Audio/Sink nodes previously verified in the PipeWire
    /// registry. Caller must remove sink entry when its node disappears.
    pub fn observe_sink(&mut self,name:String,id:u32)->Result<(),ObserveError> {
        if self.sinks.get(&name)==Some(&id) {return Ok(());}
        if self.sinks.contains_key(&name) {return Err(ObserveError::DuplicateSinkName(name));}
        if self.sinks.values().any(|&existing|existing==id) {
            return Err(ObserveError::ReusedSinkNode(id));
        }
        self.sinks.insert(name,id);
        self.revision=self.revision.saturating_add(1);
        Ok(())
    }
    pub fn remove_sink(&mut self,id:u32)->bool {
        let before=self.sinks.len();
        self.sinks.retain(|_,node| *node!=id);
        if self.sinks.len()==before{return false;}
        self.revision=self.revision.saturating_add(1);
        true
    }
    /// Returns a destination only if every observed output link from this
    /// stream reaches exactly one registered sink node.
    /// An unknown sink or no route returns None; distinct routes are errors.
    pub fn observed_sink(&self,stream_id:u32)->Result<Option<&str>,ObserveError> {
        let targets:BTreeSet<u32>=self.links.values()
            .filter(|l|l.output_node==stream_id)
            .map(|l|l.input_node)
            .collect();
        if targets.len()>1 {return Err(ObserveError::AmbiguousRoute(stream_id));}
        let Some(target)=targets.iter().next() else {return Ok(None);};
        Ok(self.sinks.iter().find(|(_,id)|*id==target).map(|(name,_)|name.as_str()))
    }
    /// Distinguish streams that have not yet been linked by WirePlumber.
    /// Avoid racing the session manager's initial route decision.
    pub fn has_output_links(&self,stream_id:u32)->bool {
        self.links.values().any(|link|link.output_node==stream_id)
    }
    pub fn confirms(&self,stream_id:u32,expected_sink:&str)->bool {
        matches!(self.observed_sink(stream_id),Ok(Some(name)) if name==expected_sink)
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn confirms_stereo_pair_without_duplicate_route() {
        let mut state=LinkState::default();
        state.observe_sink("BAM_channel_0000000000000001".into(),20).unwrap();
        state.observe_link(Link{id:30,output_node:10,input_node:20});
        state.observe_link(Link{id:31,output_node:10,input_node:20});
        assert!(state.confirms(10,"BAM_channel_0000000000000001"));
        assert_eq!(state.observed_sink(10),Ok(Some("BAM_channel_0000000000000001")));
    }
    #[test] fn multiple_distinct_destinations_fail_closed(){
        let mut state=LinkState::default();
        state.observe_sink("BAM_channel_0000000000000001".into(),20).unwrap();
        state.observe_sink("BAM_channel_0000000000000002".into(),21).unwrap();
        state.observe_link(Link{id:30,output_node:10,input_node:20});
        state.observe_link(Link{id:31,output_node:10,input_node:21});
        assert_eq!(state.observed_sink(10),Err(ObserveError::AmbiguousRoute(10)));
        assert!(!state.confirms(10,"BAM_channel_0000000000000001"));
    }
    #[test] fn removed_link_invalidates_confirmation(){
        let mut state=LinkState::default();
        state.observe_sink("BAM_channel_0000000000000001".into(),20).unwrap();
        state.observe_link(Link{id:30,output_node:10,input_node:20});
        assert!(state.confirms(10,"BAM_channel_0000000000000001"));
        state.remove_link(30);
        assert!(!state.confirms(10,"BAM_channel_0000000000000001"));
    }
    #[test] fn unavailable_sink_is_never_reported_as_success(){
        let mut state=LinkState::default();
        state.observe_link(Link{id:30,output_node:10,input_node:20});
        assert_eq!(state.observed_sink(10),Ok(None));
        state.observe_sink("BAM_channel_0000000000000001".into(),20).unwrap();
        state.remove_sink(20);
        assert_eq!(state.observed_sink(10),Ok(None));
    }
    #[test] fn recycled_node_id_cannot_inherit_old_links(){
        let mut state=LinkState::default();
        state.observe_sink("BAM_channel_0000000000000001".into(),20).unwrap();
        state.observe_link(Link{id:30,output_node:10,input_node:20});
        assert!(state.confirms(10,"BAM_channel_0000000000000001"));
        assert_eq!(state.remove_node_links(10),1);
        assert!(!state.confirms(10,"BAM_channel_0000000000000001"));
        assert!(!state.has_output_links(10));
    }
    #[test] fn duplicate_node_names_rejected(){
        let mut state=LinkState::default();
        state.observe_sink("BAM_channel_0000000000000001".into(),20).unwrap();
        assert!(matches!(state.observe_sink("BAM_channel_0000000000000001".into(),21),Err(ObserveError::DuplicateSinkName(_))));
    }
}
