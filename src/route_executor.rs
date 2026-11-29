//! Strictly sequential, control-thread-only executor for desired routing changes.
//! This module does not implement PipeWire I/O: the native backend must provide
//! authoritative live observations and ownership proof for each operation.
use crate::routing::RouteChange;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct LiveStream {
    pub node_id: u32,
    pub app_id: String,
    pub generation: u64,
    pub current_sink: Option<String>,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ExecuteError<E> {
    Backend(E),
    OwnershipUnverified(String),
    StreamDisappeared(u32),
    StaleStream(u32),
    ProvisionUnconfirmed(String),
    MoveUnconfirmed(u32),
}
pub trait NativeRouting {
    type Error;
    /// Create an exclusively BAM-owned sink. Must reject any pre-existing
    /// sink of the same name without demonstrable ownership.
    fn provision(&mut self, id: u64, name: &str, description: &str) -> Result<(), Self::Error>;
    /// Verify BAM ownership from current PipeWire registry, not merely a name.
    fn owns_sink(&mut self, name: &str) -> Result<bool, Self::Error>;
    fn stream(&mut self, id: u32) -> Result<Option<LiveStream>, Self::Error>;
    /// Authoritative snapshot: all playback streams of the named app visible
    /// in this PipeWire registry generation. The UI must never supply node IDs.
    fn streams_for_app(&mut self, app: &str) -> Result<Vec<LiveStream>, Self::Error>;
    fn move_stream(&mut self, id: u32, destination: &str) -> Result<(), Self::Error>;
}
/// Execute in graph-control thread. A missing stream is an explicit failure,
/// rather than silent success. Any failure aborts further operations.
/// No default device changes, no sink deletion, no audio callback blocking.
pub fn execute<B: NativeRouting>(
    backend: &mut B, plan: &[RouteChange]
) -> Result<(), ExecuteError<B::Error>> {
    for action in plan {
        match action {
            RouteChange::Provision {channel_id,sink_name,description} => {
                if backend.owns_sink(sink_name).map_err(ExecuteError::Backend)? {
                    continue; // observed, verifiably BAM-owned
                }
                backend.provision(*channel_id,sink_name,description).map_err(ExecuteError::Backend)?;
                if !backend.owns_sink(sink_name).map_err(ExecuteError::Backend)? {
                    return Err(ExecuteError::ProvisionUnconfirmed(sink_name.clone()));
                }
            }
            RouteChange::Move {node_id,generation,destination} => {
                if !backend.owns_sink(destination).map_err(ExecuteError::Backend)? {
                    return Err(ExecuteError::OwnershipUnverified(destination.clone()));
                }
                let actual=backend.stream(*node_id).map_err(ExecuteError::Backend)?
                    .ok_or(ExecuteError::StreamDisappeared(*node_id))?;
                if actual.generation != *generation {
                    return Err(ExecuteError::StaleStream(*node_id));
                }
                if actual.current_sink.as_deref() == Some(destination.as_str()) {
                    continue;
                }
                backend.move_stream(*node_id,destination).map_err(ExecuteError::Backend)?;
                let check=backend.stream(*node_id).map_err(ExecuteError::Backend)?
                    .ok_or(ExecuteError::StreamDisappeared(*node_id))?;
                if check.generation != *generation { return Err(ExecuteError::StaleStream(*node_id)); }
                if check.current_sink.as_deref() != Some(destination.as_str()) {
                    return Err(ExecuteError::MoveUnconfirmed(*node_id));
                }
            }
        }
    }
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::{BTreeMap,BTreeSet};
    #[derive(Default)]
    struct Mock {
        sinks:BTreeSet<String>,
        streams:BTreeMap<u32,LiveStream>,
        calls:Vec<String>,
        refuse_move:bool,
    }
    impl NativeRouting for Mock {
        type Error=();
        fn provision(&mut self,_id:u64,name:&str,_description:&str)->Result<(),()> {
            self.sinks.insert(name.into());
            self.calls.push(format!("create:{name}"));
            Ok(())
        }
        fn owns_sink(&mut self,name:&str)->Result<bool,()> {
            Ok(self.sinks.contains(name))
        }
        fn stream(&mut self,id:u32)->Result<Option<LiveStream>,()> {
            Ok(self.streams.get(&id).cloned())
        }
        fn streams_for_app(&mut self,app:&str)->Result<Vec<LiveStream>,()> {
            Ok(self.streams.values().filter(|s|s.app_id==app).cloned().collect())
        }
        fn move_stream(&mut self,id:u32,destination:&str)->Result<(),()> {
            self.calls.push(format!("move:{id}:{destination}"));
            if !self.refuse_move { self.streams.get_mut(&id).unwrap().current_sink=Some(destination.into()); }
            Ok(())
        }
    }
    fn move_to(generation:u64)->RouteChange {
        RouteChange::Move {node_id:12,generation,destination:"BAM_channel_1".into()}
    }
    fn mock()->Mock {
        let mut b=Mock::default();
        b.sinks.insert("BAM_channel_1".into());
        b.streams.insert(12,LiveStream{node_id:12,app_id:"vlc".into(),generation:4,current_sink:None});
        b
    }
    #[test] fn verifies_provision_before_move() {
        let mut b=mock(); b.sinks.clear();
        let plan=[RouteChange::Provision {channel_id:1,sink_name:"BAM_channel_1".into(),description:"Music".into()},move_to(4)];
        assert_eq!(execute(&mut b,&plan),Ok(()));
        assert_eq!(b.calls,vec!["create:BAM_channel_1","move:12:BAM_channel_1"]);
    }
    #[test] fn refuses_unowned_destination() {
        let mut b=mock(); b.sinks.clear();
        assert_eq!(execute(&mut b,&[move_to(4)]),Err(ExecuteError::OwnershipUnverified("BAM_channel_1".into())));
        assert!(b.calls.is_empty());
    }
    #[test] fn refuses_stale_generation() {
        let mut b=mock();
        assert_eq!(execute(&mut b,&[move_to(3)]),Err(ExecuteError::StaleStream(12)));
        assert!(b.calls.is_empty());
    }
    #[test] fn no_redundant_move() {
        let mut b=mock();
        b.streams.get_mut(&12).unwrap().current_sink=Some("BAM_channel_1".into());
        assert_eq!(execute(&mut b,&[move_to(4)]),Ok(()));
        assert!(b.calls.is_empty());
    }
    #[test] fn unconfirmed_move_is_failure() {
        let mut b=mock(); b.refuse_move=true;
        assert_eq!(execute(&mut b,&[move_to(4)]),Err(ExecuteError::MoveUnconfirmed(12)));
    }
}
