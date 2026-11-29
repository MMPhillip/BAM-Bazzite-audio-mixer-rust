//! Native PipeWire metadata routing primitive for WirePlumber 0.5.
//!
//! The "default" PipeWire metadata object's target.object key is the
//! WirePlumber-supported way to move an existing stream. This module only
//! submits a routing hint. It MUST NOT be interpreted as proof that a stream
//! moved; the graph observer must independently confirm links and node identity.
//! No pactl, subprocess or Python is involved.
use pipewire::metadata::Metadata;

#[derive(Debug,Clone,Copy,PartialEq,Eq)]
pub enum TargetError {
    InvalidStream,
    InvalidTarget,
}
const TYPE_JSON:&str="Spa:String:JSON";
const KEY_TARGET:&str="target.object";
fn validated_target(sink:&str)->Result<String,TargetError> {
    let suffix=sink.strip_prefix("BAM_channel_").ok_or(TargetError::InvalidTarget)?;
    if suffix.len()!=16 || !suffix.bytes().all(|b|b.is_ascii_hexdigit()) {
        return Err(TargetError::InvalidTarget);
    }
    // Exactly stable, machine-generated ASCII; safe to encode as JSON string.
    Ok(format!("\"{sink}\""))
}
pub struct TargetMetadata {
    // Must be a proxy for the well-known metadata.name == "default" object.
    metadata:Metadata,
}
impl TargetMetadata {
    /// Construct only from the registry object whose metadata.name was verified
    /// as "default"; binding an arbitrary metadata object would not route audio.
    pub fn from_verified_default(metadata:Metadata)->Self { Self { metadata } }

    /// Submit a request for a previously authenticated playback stream node.
    /// No result means the server accepted the change, only that it was sent.
    /// For an actual route confirmation, inspect PipeWire graph link events.
    pub fn submit_target(&self,stream_id:u32,sink_name:&str)->Result<(),TargetError> {
        if stream_id==0 || stream_id==u32::MAX {return Err(TargetError::InvalidStream);}
        let encoded=validated_target(sink_name)?;
        self.metadata.set_property(stream_id,KEY_TARGET,Some(TYPE_JSON),Some(&encoded));
        Ok(())
    }
    /// When a channel is deleted, the graph coordinator may explicitly
    /// remove BAM's target hint after confirming the stream has an alternate
    /// route. Never clear other applications' metadata without authorization.
    pub fn clear_target(&self,stream_id:u32)->Result<(),TargetError> {
        if stream_id==0 || stream_id==u32::MAX {return Err(TargetError::InvalidStream);}
        self.metadata.set_property(stream_id,KEY_TARGET,None,None);
        Ok(())
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn valid_channel_name_encodes_as_json_string(){
        assert_eq!(validated_target("BAM_channel_0000000000000001"),
            Ok("\"BAM_channel_0000000000000001\"".into()));
    }
    #[test] fn reject_foreign_or_injectable_targets(){
        for value in ["alsa_output.usb", "BAM_channel_x",
            "BAM_channel_0000000000000001\"", "BAM_channel_1",
            "BAM_channel_00000000000000aa\n", ""] {
            assert_eq!(validated_target(value),Err(TargetError::InvalidTarget));
        }
    }
}
