//! BAM routing planner: generates ordered desired graph changes, never touches PipeWire.
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone,Debug,PartialEq,Eq)]
pub struct Channel {
    pub id: String,
    pub name: String,
    pub sink_name: String,
    pub apps: Vec<String>,
    pub enabled: bool,
}
#[derive(Clone,Debug,PartialEq,Eq)]
pub struct Stream { pub node_id: u32, pub app: String }
#[derive(Clone,Debug,PartialEq,Eq)]
pub struct OwnedSink { pub channel_id: String, pub sink_name: String }
#[derive(Clone,Debug,PartialEq,Eq)]
pub enum Action {
    CreateSink { channel_id: String, sink_name: String, description: String },
    MoveStream { node_id: u32, channel_id: String, sink_name: String },
}
#[derive(Clone,Debug,PartialEq,Eq)]
pub enum PlanError { DuplicateChannel, DuplicateApplication, DuplicateNode(u32), AmbiguousSink, UnownedSink(String) }

/// Only the native adapter may execute this plan, and must re-observe between phases.
/// Never adopts/deletes a sink that the BAM process has not proven it owns.
/// Never modifies default outputs or unassigned streams.
pub fn plan(channels: &[Channel], streams: &[Stream], owned: &[OwnedSink]) -> Result<Vec<Action>, PlanError> {
    let mut channel_ids = BTreeSet::new();
    let mut sink_names = BTreeSet::new();
    let mut app_ids = BTreeSet::new();
    for channel in channels {
        if !channel_ids.insert(&channel.id) || !sink_names.insert(&channel.sink_name) {
            return Err(PlanError::DuplicateChannel);
        }
        for app in &channel.apps {
            if !app_ids.insert(app) { return Err(PlanError::DuplicateApplication); }
        }
    }
    let mut seen_nodes = BTreeSet::new();
    for stream in streams {
        if !seen_nodes.insert(stream.node_id) { return Err(PlanError::DuplicateNode(stream.node_id)); }
    }
    let mut existing = BTreeMap::new();
    let mut existing_names = BTreeSet::new();
    for sink in owned {
        if !existing_names.insert(&sink.sink_name) || existing.insert(&sink.channel_id, &sink.sink_name).is_some() {
            return Err(PlanError::AmbiguousSink);
        }
    }
    let mut result = Vec::new();
    for channel in channels.iter().filter(|ch| ch.enabled) {
        match existing.get(&channel.id) {
            Some(name) if **name == channel.sink_name => (),
            Some(_) => return Err(PlanError::UnownedSink(channel.id.clone())),
            None if existing_names.contains(&channel.sink_name) => return Err(PlanError::UnownedSink(channel.sink_name.clone())),
            None => result.push(Action::CreateSink {
                channel_id: channel.id.clone(),
                sink_name: channel.sink_name.clone(),
                description: channel.name.clone(),
            }),
        }
    }
    for stream in streams {
        if let Some(channel) = channels.iter().find(|c| c.enabled && c.apps.iter().any(|a| a == &stream.app)) {
            result.push(Action::MoveStream {
                node_id: stream.node_id,
                channel_id: channel.id.clone(),
                sink_name: channel.sink_name.clone(),
            });
        }
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn creates_sink_before_moving_multiple_apps() {
        let ch = Channel { id: "ch_0001".into(), name: "Musica".into(), sink_name: "BAM_musica".into(), apps: vec!["vlc".into(),"spotify".into()], enabled: true };
        let actions = plan(&[ch], &[Stream {node_id: 10, app: "vlc".into()}, Stream {node_id: 11, app: "spotify".into()}], &[]).unwrap();
        assert_eq!(actions.len(),3);
        assert!(matches!(actions[0],Action::CreateSink{..}));
    }
    #[test]
    fn does_not_route_unassigned_apps() {
        let result=plan(&[], &[Stream {node_id: 10,app: "zen".into()}], &[]).unwrap();
        assert!(result.is_empty());
    }
    #[test]
    fn refuses_duplicate_stream_id() {
        let st = Stream {node_id: 5, app: "vlc".into()};
        assert_eq!(plan(&[], &[st.clone(),st], &[]), Err(PlanError::DuplicateNode(5)));
    }
}
