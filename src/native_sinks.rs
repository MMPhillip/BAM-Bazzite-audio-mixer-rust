//! Native PipeWire virtual output factory. Runtime opt-in, not wired to
//! the installed mixer. All methods MUST run in the PipeWire control thread.
//! Never creates a persistent object; every sink is scoped to this client and
//! explicitly released on normal shutdown. No external commands or Python.
use std::collections::{BTreeMap,BTreeSet};
use pipewire::{core::CoreBox,node::Node};
use pipewire::properties::properties;

const LIMIT:usize=64;
#[derive(Debug)]
pub enum SinkError {
    InvalidName, InvalidDescription, Capacity, DuplicateId,
    DuplicateName, MissingChannel, PipeWire(pipewire::Error),
}
/// An adapter-created proxy is retained for the full lifetime of its sink.
/// This type is deliberately neither Send nor Sync, just like PipeWire Core.
pub struct NativeSinks<'a> {
    // Proxies drop before the Core that created them.
    nodes:BTreeMap<u64,(String,Node)>,
    core:CoreBox<'a>,
}
fn valid_name(value:&str)->bool {
    value.starts_with("BAM_channel_") && value.len()<=96 &&
    value.bytes().all(|b|b.is_ascii_alphanumeric()||b==b'_')
}
fn valid_description(value:&str)->bool {
    !value.trim().is_empty() && value.len()<=128 && !value.chars().any(char::is_control)
}
impl<'a> NativeSinks<'a> {
    pub fn new(core:CoreBox<'a>)->Self { Self {nodes:BTreeMap::new(),core} }
    pub fn has_local_proxy(&self,id:u64)->bool {self.nodes.contains_key(&id)}
    /// Issues a PipeWire create request and holds the returned proxy.
    /// IMPORTANT: this alone is NOT proof the server created the sink:
    /// a registry observer must confirm node.name, media.class and session
    /// ownership before a routing executor may move application streams.
    pub fn create_pending(&mut self,id:u64,sink_name:&str,display_name:&str)->Result<(),SinkError> {
        if id==0 || !valid_name(sink_name) || sink_name!=format!("BAM_channel_{id:016x}") {
            return Err(SinkError::InvalidName);
        }
        if !valid_description(display_name) {return Err(SinkError::InvalidDescription);}
        if self.nodes.len()>=LIMIT {return Err(SinkError::Capacity);}
        if self.nodes.contains_key(&id){return Err(SinkError::DuplicateId);}
        if self.nodes.values().any(|(name,_)| name==sink_name){return Err(SinkError::DuplicateName);}
        let description=format!("BAM — {display_name}");
        let args=properties! {
            "factory.name" => "support.null-audio-sink",
            "node.name" => sink_name,
            "node.description" => description,
            "media.class" => "Audio/Sink",
            "node.virtual" => "true",
            "object.linger" => "false",
            "audio.position" => "[ FL FR ]",
        };
        let node:Node=self.core.create_object("adapter",&args)
            .map_err(SinkError::PipeWire)?;
        self.nodes.insert(id,(sink_name.to_owned(),node));
        Ok(())
    }
    /// Called after streams have been detached/relocated. Does not delete
    /// any external object, only the proxy created by this Core.
    pub fn remove_pending(&mut self,id:u64)->Result<(),SinkError> {
        let (_name,node)=self.nodes.remove(&id).ok_or(SinkError::MissingChannel)?;
        self.core.destroy_object(node).map_err(SinkError::PipeWire)?;
        Ok(())
    }
    pub fn local_channel_ids(&self)->BTreeSet<u64> {
        self.nodes.keys().copied().collect()
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn rejects_user_supplied_hardware_names(){
        for name in ["", "alsa_output.usb-Headset","BAM music","BAM_channel_x/../target"] {
            assert!(!valid_name(name));
        }
        assert!(valid_name("BAM_channel_0000000000000001"));
    }
    #[test] fn description_cannot_inject_lines(){
        assert!(valid_description("Música / Navegador"));
        assert!(!valid_description("a\nnode.name=evil"));
        assert!(!valid_description(""));
    }
}
