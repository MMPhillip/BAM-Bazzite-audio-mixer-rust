//! Pure Rust graph reconciler, kept off the real-time audio callback.
//! Produces validated actions for an executor; does not access PipeWire.
use crate::channel_registry::Registry;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Playback {
    pub node_id: u32,
    pub generation: u64,
    pub app_id: String,
    pub current_sink: Option<String>,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct OwnedSink {
    pub channel_id: u64,
    pub sink_name: String,
    pub generation: u64,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum RouteChange {
    Provision { channel_id: u64, sink_name: String, description: String },
    Move { node_id: u32, generation: u64, destination: String },
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum RouteError {
    DuplicateNode(u32),
    DuplicateSink(String),
    SinkOwnershipConflict(u64),
    UnownedDestination(String),
}
/// No time-of-check/time-of-use guarantees: the executor MUST recheck source node
/// generation, destination ownership, and live topology before every operation.
/// The planner deliberately never emits a sink delete or default-output change.
pub fn reconcile(
    registry: &Registry,
    playbacks: &[Playback],
    owned_sinks: &[OwnedSink],
) -> Result<Vec<RouteChange>, RouteError> {
    let mut seen_nodes = BTreeSet::new();
    for stream in playbacks {
        if !seen_nodes.insert(stream.node_id) {
            return Err(RouteError::DuplicateNode(stream.node_id));
        }
    }
    let mut owners = BTreeMap::<u64, &str>::new();
    let mut sink_names = BTreeSet::new();
    for sink in owned_sinks {
        if !sink_names.insert(sink.sink_name.as_str()) {
            return Err(RouteError::DuplicateSink(sink.sink_name.clone()));
        }
        if owners.insert(sink.channel_id, &sink.sink_name).is_some() {
            return Err(RouteError::SinkOwnershipConflict(sink.channel_id));
        }
    }
    let mut changes = Vec::new();
    for channel in registry.channels() {
        match owners.get(&channel.id) {
            Some(name) if *name == channel.sink_name => (),
            Some(_) => return Err(RouteError::SinkOwnershipConflict(channel.id)),
            None if sink_names.contains(channel.sink_name.as_str()) =>
                return Err(RouteError::UnownedDestination(channel.sink_name.clone())),
            None => changes.push(RouteChange::Provision {
                channel_id: channel.id,
                sink_name: channel.sink_name.clone(),
                description: channel.title.clone(),
            }),
        }
    }
    for playback in playbacks {
        if let Some(channel_id) = registry.owner(&playback.app_id) {
            let channel = registry.channel(channel_id).expect("registry consistency");
            if playback.current_sink.as_deref() != Some(channel.sink_name.as_str()) {
                changes.push(RouteChange::Move {
                    node_id: playback.node_id,
                    generation: playback.generation,
                    destination: channel.sink_name.clone(),
                });
            }
        }
    }
    Ok(changes)
}
#[cfg(test)]
mod tests {
    use super::*;
    fn setup() -> (Registry,u64,u64) {
        let mut registry=Registry::new();
        let music=registry.create("Música").unwrap();
        let browser=registry.create("Navegador").unwrap();
        registry.assign(music,"vlc").unwrap();
        registry.assign(music,"spotify").unwrap();
        registry.assign(browser,"zen").unwrap();
        (registry,music,browser)
    }
    fn stream(id:u32,app:&str,sink:Option<String>)->Playback {
        Playback{node_id:id,generation:3,app_id:app.into(),current_sink:sink}
    }
    #[test] fn creates_each_sink_then_routes_assigned_apps() {
        let (registry,_,_)=setup();
        let result=reconcile(&registry,&[stream(10,"vlc",None),stream(11,"spotify",None),stream(12,"other",None)],&[]).unwrap();
        assert_eq!(result.len(),4);
        assert!(matches!(result[0],RouteChange::Provision{..}));
        assert!(matches!(result[1],RouteChange::Provision{..}));
        assert!(matches!(result[2],RouteChange::Move{node_id:10,..}));
        assert!(matches!(result[3],RouteChange::Move{node_id:11,..}));
    }
    #[test] fn stable_graph_generates_no_changes() {
        let (registry,music,browser)=setup();
        let channels:Vec<_>=registry.channels().map(|c|OwnedSink{channel_id:c.id,sink_name:c.sink_name.clone(),generation:1}).collect();
        let output=registry.channel(music).unwrap().sink_name.clone();
        let browser_sink=registry.channel(browser).unwrap().sink_name.clone();
        let result=reconcile(&registry,&[stream(10,"vlc",Some(output)),stream(11,"zen",Some(browser_sink))],&channels).unwrap();
        assert!(result.is_empty());
    }
    #[test] fn reassignment_only_moves_affected_stream() {
        let (mut registry,music,browser)=setup();
        let sinks:Vec<_>=registry.channels().map(|c|OwnedSink{channel_id:c.id,sink_name:c.sink_name.clone(),generation:1}).collect();
        let music_sink=registry.channel(music).unwrap().sink_name.clone();
        registry.assign(browser,"vlc").unwrap();
        let actions=reconcile(&registry,&[stream(10,"vlc",Some(music_sink))],&sinks).unwrap();
        assert_eq!(actions.len(),1);
        assert!(matches!(actions[0],RouteChange::Move{node_id:10,generation:3,..}));
    }
    #[test] fn reject_foreign_duplicate_sink_observations() {
        let (registry,music,_)=setup();
        let expected=registry.channel(music).unwrap().sink_name.clone();
        let wrong=OwnedSink{channel_id:999,sink_name:expected,generation:4};
        assert!(matches!(reconcile(&registry,&[],&[wrong]),Err(RouteError::UnownedDestination(_))));
    }
    #[test] fn rejects_reused_node_ids_with_different_generations() {
        let (registry,_,_)=setup();
        assert_eq!(reconcile(&registry,&[stream(12,"vlc",None),stream(12,"zen",None)],&[]),
            Err(RouteError::DuplicateNode(12)));
    }
}
