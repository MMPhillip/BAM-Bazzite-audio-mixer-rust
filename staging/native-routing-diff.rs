//! Event-driven scheduling for future native PipeWire graph reconciliation.
//! Model-only: no graph mutations or audio processing in this module.
use std::collections::{BTreeMap, BTreeSet};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ObservedStream {
    pub node_id: u32,
    pub app_id: String,
    pub current_sink: Option<String>,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DesiredChannel {
    pub id: String,
    pub sink: String,
    pub enabled: bool,
    pub apps: BTreeSet<String>,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Change {
    Move { node_id: u32, destination: String },
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Error {
    DuplicateApp(String),
    DuplicateNode(u32),
}
/// Pure diff. The PipeWire executor must verify generation and ownership before
/// applying each change; this module never issues audio commands.
pub fn diff(channels: &[DesiredChannel], streams: &[ObservedStream]) -> Result<Vec<Change>, Error> {
    let mut assignment = BTreeMap::<&str, &str>::new();
    for channel in channels.iter().filter(|c| c.enabled) {
        for app in &channel.apps {
            if assignment.insert(app.as_str(), channel.sink.as_str()).is_some() {
                return Err(Error::DuplicateApp(app.clone()));
            }
        }
    }
    let mut seen = BTreeSet::new();
    let mut changes = Vec::new();
    for stream in streams {
        if !seen.insert(stream.node_id) {
            return Err(Error::DuplicateNode(stream.node_id));
        }
        if let Some(target) = assignment.get(stream.app_id.as_str()) {
            if stream.current_sink.as_deref() != Some(*target) {
                changes.push(Change::Move {node_id: stream.node_id, destination: (*target).to_owned()});
            }
        }
    }
    Ok(changes)
}
#[cfg(test)]
mod tests {
    use super::*;
    fn channel() -> DesiredChannel {
        DesiredChannel {id:"ch_0001".into(),sink:"BAM_musica".into(),enabled:true,apps:["vlc".to_string(),"spotify".to_string()].into_iter().collect()}
    }
    #[test]
    fn already_assigned_stream_creates_no_changes() {
        assert_eq!(diff(&[channel()], &[ObservedStream{node_id:1,app_id:"vlc".into(),current_sink:Some("BAM_musica".into())}]), Ok(vec![]));
    }
    #[test]
    fn changed_app_destination_creates_one_move() {
        assert_eq!(diff(&[channel()], &[ObservedStream{node_id:1,app_id:"vlc".into(),current_sink:Some("BAM_sistema".into())}]), Ok(vec![Change::Move{node_id:1,destination:"BAM_musica".into()}]));
    }
    #[test]
    fn unassigned_app_is_left_alone() {
        assert_eq!(diff(&[channel()], &[ObservedStream{node_id:1,app_id:"game".into(),current_sink:None}]), Ok(vec![]));
    }
    #[test]
    fn duplicate_app_assignment_is_rejected() {
        let mut second = channel();
        second.id="ch_0002".into();
        second.sink="BAM_outro".into();
        assert_eq!(diff(&[channel(),second], &[]), Err(Error::DuplicateApp("spotify".into())));
    }
}
