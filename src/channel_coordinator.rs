//! Native Rust control-plane coordination; not a PipeWire backend.
//! Application assignment changes are staged, applied to the audio graph,
//! then committed to Registry only on independent readback confirmation.
//! This prevents the UI from displaying a transfer that the server rejected.
use crate::{
    channel_registry::{Registry,RegistryError},
    channel_audio::{ChannelRuntime,ChannelSignal},
    route_executor::{NativeRouting,ExecuteError,LiveStream,execute},
    routing::RouteChange,
};
use std::{sync::Arc, collections::BTreeSet};

pub struct Coordinator {
    registry:Registry,
    signals:ChannelRuntime,
}
#[derive(Debug)]
pub enum TransferError<E> {
    Registry(RegistryError),
    Routing(ExecuteError<E>),
    SinkNotReady,
    UnexpectedStream(u32),
    DuplicateStream(u32),
}
impl Default for Coordinator {
    fn default()->Self {
        Self{registry:Registry::new(),signals:ChannelRuntime::default()}
    }
}
impl Coordinator {
    pub fn new()->Self {Self::default()}
    pub fn registry(&self)->&Registry {&self.registry}
    pub fn signal(&self,id:u64)->Option<Arc<ChannelSignal>> {self.signals.get(id)}
    pub fn create(&mut self,name:&str)->Result<u64,RegistryError> {
        let id=self.registry.create(name)?;
        // Signal state is preallocated on control thread, before graph callbacks.
        self.signals.add(id).expect("new channel ID");
        Ok(id)
    }
    pub fn rename(&mut self,id:u64,name:&str)->Result<(),RegistryError> {
        self.registry.rename(id,name)
    }
    pub fn delete_empty(&mut self,id:u64)->Result<(),RegistryError> {
        self.registry.delete_empty(id)?;
        self.signals.remove(id);
        Ok(())
    }
    /// All available playback streams for app must have their observed
    /// generation checked by the backend. A failed transfer never changes
    /// Registry ownership. Even previously assigned apps are checked: a new
    /// player stream may appear after a track change or an app restart.
    pub fn transfer<B:NativeRouting>(
        &mut self, backend:&mut B,id:u64,app:&str
    )->Result<(),TransferError<B::Error>> {
        let channel=self.registry.channel(id).ok_or(
            TransferError::Registry(RegistryError::NoSuchChannel))?;
        let destination=channel.sink_name.clone();
        // Do not short-circuit existing ownership. PipeWire may have created
        // a fresh node with a different ID after the previous playback ended.
        // Validate application IDs before touching a live graph.
        // The validation is shared with the registry, not guessed here.
        if !crate::channel_registry::is_valid_app(app) {
            return Err(TransferError::Registry(RegistryError::InvalidApp));
        }
        if !backend.owns_sink(&destination)
            .map_err(|e|TransferError::Routing(ExecuteError::Backend(e)))? {
            return Err(TransferError::SinkNotReady);
        }
        // Take the full app inventory from the authoritative backend.
        // The UI cannot inject/omit source node IDs.
        let live_streams=backend.streams_for_app(app)
            .map_err(|e|TransferError::Routing(ExecuteError::Backend(e)))?;
        // Preflight every stream against a fresh backend observation.
        // No mutation happens if any check fails.
        let mut ids=BTreeSet::new();
        for stream in &live_streams {
            if !ids.insert(stream.node_id) {
                return Err(TransferError::DuplicateStream(stream.node_id));
            }
            let observed=backend.stream(stream.node_id)
                .map_err(|e|TransferError::Routing(ExecuteError::Backend(e)))?
                .ok_or(TransferError::UnexpectedStream(stream.node_id))?;
            if observed.app_id != app || stream.app_id != app {
                return Err(TransferError::UnexpectedStream(stream.node_id));
            }
            if observed.generation != stream.generation {
                return Err(TransferError::Routing(ExecuteError::StaleStream(stream.node_id)));
            }
        }
        let changes:Vec<_>=live_streams.iter().map(|stream|
            RouteChange::Move{
                node_id:stream.node_id,
                generation:stream.generation,
                destination:destination.clone(),
            }
        ).collect();
        execute(backend,&changes).map_err(TransferError::Routing)?;
        self.registry.assign(id,app).map_err(TransferError::Registry)?;
        Ok(())
    }
    /// Re-apply all persisted app assignments after graph events/reconnects.
    /// Caller must invoke this off the realtime process callback and retry on
    /// transient server errors. A single failing assignment stops the pass.
    pub fn reconcile_assigned<B:NativeRouting>(
        &mut self, backend:&mut B,
    )->Result<(),TransferError<B::Error>> {
        let assignments:Vec<(u64,String)>=self.registry.channels()
            .flat_map(|channel|channel.applications.iter()
                .map(move |app|(channel.id,app.clone())))
            .collect();
        for (channel_id,app) in assignments {
            self.transfer(backend,channel_id,&app)?;
        }
        Ok(())
    }

}
#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::{BTreeSet,BTreeMap};
    #[derive(Default)]
    struct Backend {
        sinks:BTreeSet<String>,
        streams:BTreeMap<u32,LiveStream>,
        deny:bool,
    }
    impl NativeRouting for Backend {
        type Error=();
        fn provision(&mut self,_id:u64,name:&str,_description:&str)->Result<(),()>{
            self.sinks.insert(name.into());Ok(())
        }
        fn owns_sink(&mut self,name:&str)->Result<bool,()> {Ok(self.sinks.contains(name))}
        fn stream(&mut self,id:u32)->Result<Option<LiveStream>,()>{
            Ok(self.streams.get(&id).cloned())
        }
        fn streams_for_app(&mut self,app:&str)->Result<Vec<LiveStream>,()>{
            Ok(self.streams.values().filter(|s|s.app_id==app).cloned().collect())
        }
        fn move_stream(&mut self,id:u32,destination:&str)->Result<(),()> {
            if !self.deny {self.streams.get_mut(&id).unwrap().current_sink=Some(destination.into());}
            Ok(())
        }
    }
    #[test]
    fn transfer_commits_only_after_audio_readback() {
        let mut coord=Coordinator::new();
        let first=coord.create("Music").unwrap();
        let second=coord.create("Browser").unwrap();
        let mut backend=Backend::default();
        let a=coord.registry().channel(first).unwrap().sink_name.clone();
        let b=coord.registry().channel(second).unwrap().sink_name.clone();
        backend.sinks.insert(a);
        backend.sinks.insert(b.clone());
        let stream=LiveStream{node_id:42,app_id:"vlc".into(),generation:10,current_sink:None};
        backend.streams.insert(42,stream.clone());
        coord.transfer(&mut backend,first,"vlc").unwrap();
        assert_eq!(coord.registry().owner("vlc"),Some(first));
        backend.deny=true;
        assert!(coord.transfer(&mut backend,second,"vlc").is_err());
        assert_eq!(coord.registry().owner("vlc"),Some(first));
        assert_ne!(backend.streams.get(&42).unwrap().current_sink.as_deref(),Some(b.as_str()));
    }
    #[test]
    fn empty_stream_list_registers_future_app_without_routing(){
        let mut coord=Coordinator::new();
        let id=coord.create("Music").unwrap();
        let mut backend=Backend::default();
        backend.sinks.insert(coord.registry().channel(id).unwrap().sink_name.clone());
        coord.transfer(&mut backend,id,"vlc").unwrap();
        assert_eq!(coord.registry().owner("vlc"),Some(id));
    }
    #[test]
    fn refuses_to_move_unrelated_app_stream() {
        let mut coord=Coordinator::new();
        let id=coord.create("Music").unwrap();
        let mut backend=Backend::default();
        backend.sinks.insert(coord.registry().channel(id).unwrap().sink_name.clone());
        let unrelated=LiveStream{node_id:43,app_id:"zen".into(),generation:1,current_sink:None};
        backend.streams.insert(43,unrelated.clone());
        // Registering a future VLC assignment cannot move Zen's stream.
        coord.transfer(&mut backend,id,"vlc").unwrap();
        assert!(backend.streams.get(&43).unwrap().current_sink.is_none());
        assert_eq!(coord.registry().owner("vlc"),Some(id));
        assert_eq!(coord.registry().owner("zen"),None);
    }
    #[test]
    fn full_authoritative_inventory_moves_every_stream(){
        let mut coord=Coordinator::new();
        let id=coord.create("Music").unwrap();
        let mut backend=Backend::default();
        let sink=coord.registry().channel(id).unwrap().sink_name.clone();
        backend.sinks.insert(sink.clone());
        for node_id in [10,11]{
            backend.streams.insert(node_id,LiveStream{
                node_id,app_id:"vlc".into(),generation:1,current_sink:None,
            });
        }
        coord.transfer(&mut backend,id,"vlc").unwrap();
        assert_eq!(coord.registry().owner("vlc"),Some(id));
        for node_id in [10,11]{
            assert_eq!(backend.streams.get(&node_id).unwrap().current_sink.as_deref(),Some(sink.as_str()));
        }
    }

    #[test]
    fn returning_stream_is_routed_after_track_change() {
        let mut coord=Coordinator::new();
        let music=coord.create("Música").unwrap();
        let mut backend=Backend::default();
        let destination=coord.registry().channel(music).unwrap().sink_name.clone();
        backend.sinks.insert(destination.clone());
        backend.streams.insert(10,LiveStream{
            node_id:10,app_id:"vlc".into(),generation:1,current_sink:None,
        });
        coord.transfer(&mut backend,music,"vlc").unwrap();
        assert_eq!(backend.streams.get(&10).unwrap().current_sink.as_deref(),Some(destination.as_str()));
        backend.streams.remove(&10);
        backend.streams.insert(11,LiveStream{
            node_id:11,app_id:"vlc".into(),generation:2,current_sink:None,
        });
        coord.reconcile_assigned(&mut backend).unwrap();
        assert_eq!(backend.streams.get(&11).unwrap().current_sink.as_deref(),Some(destination.as_str()));
        assert_eq!(coord.registry().owner("vlc"),Some(music));
    }
    #[test]
    fn already_correct_stream_does_not_move_again() {
        let mut coord=Coordinator::new();
        let music=coord.create("Música").unwrap();
        let mut backend=Backend::default();
        let destination=coord.registry().channel(music).unwrap().sink_name.clone();
        backend.sinks.insert(destination.clone());
        backend.streams.insert(10,LiveStream{
            node_id:10,app_id:"vlc".into(),generation:1,current_sink:Some(destination),
        });
        backend.deny=true; // If an unnecessary move occurs, readback fails.
        coord.transfer(&mut backend,music,"vlc").unwrap();
        coord.reconcile_assigned(&mut backend).unwrap();
    }

}
