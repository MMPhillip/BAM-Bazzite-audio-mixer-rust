//! Authoritative Rust channel registry. No PipeWire writes in this module.
use std::collections::{BTreeMap,BTreeSet};

#[derive(Debug,Clone,PartialEq,Eq)]
pub struct Channel {
    pub id:u64,
    pub title:String,
    pub sink_name:String,
    pub applications:BTreeSet<String>,
}
#[derive(Debug)]
pub struct Registry {
    next_id:u64,
    channels:BTreeMap<u64,Channel>,
    app_owner:BTreeMap<String,u64>,
}
#[derive(Debug,Clone,PartialEq,Eq)]
pub enum RegistryError {
    EmptyName, InvalidApp, NoSuchChannel, DuplicateName, OccupiedChannel,
    InvalidSink, Capacity,
}
const MAX_CHANNELS:usize=64;
pub(crate) fn is_valid_app(app:&str)->bool {
    !app.is_empty() && app.len()<=128 && app.bytes().all(|x|x.is_ascii_alphanumeric()||matches!(x,b'_'|b'-'|b'.'))
}
fn sink_for(id:u64)->String { format!("BAM_channel_{id:016x}") }
impl Default for Registry {
    fn default()->Self { Self { next_id: 1, channels: BTreeMap::new(), app_owner: BTreeMap::new() } }
}
impl Registry {
    pub fn new()->Self { Self::default() }
    pub fn channels(&self)->impl Iterator<Item=&Channel> {self.channels.values()}
    pub fn owner(&self,app:&str)->Option<u64> {self.app_owner.get(app).copied()}
    pub fn channel(&self,id:u64)->Option<&Channel> {self.channels.get(&id)}
    pub fn create(&mut self,title:&str)->Result<u64,RegistryError> {
        let title=title.trim();
        if title.is_empty() || title.len()>128 || title.chars().any(char::is_control) {return Err(RegistryError::EmptyName);}
        if self.channels.len()>=MAX_CHANNELS {return Err(RegistryError::Capacity);}
        if self.channels.values().any(|c|c.title.eq_ignore_ascii_case(title)){return Err(RegistryError::DuplicateName);}
        let id=self.next_id;
        self.next_id=self.next_id.checked_add(1).ok_or(RegistryError::Capacity)?;
        self.channels.insert(id, Channel{id,title:title.into(),sink_name:sink_for(id),applications:BTreeSet::new()});
        Ok(id)
    }
    pub fn rename(&mut self,id:u64,title:&str)->Result<(),RegistryError> {
        let title=title.trim();
        if title.is_empty()||title.len()>128||title.chars().any(char::is_control){return Err(RegistryError::EmptyName);}
        if self.channels.values().any(|c|c.id!=id && c.title.eq_ignore_ascii_case(title)){return Err(RegistryError::DuplicateName);}
        self.channels.get_mut(&id).ok_or(RegistryError::NoSuchChannel)?.title=title.into();
        Ok(())
    }
    /// Transfer ownership atomically. Runtime graph transition is done separately
    /// after the new sink is confirmed ready.
    pub fn assign(&mut self,id:u64,app:&str)->Result<Option<u64>,RegistryError> {
        if !is_valid_app(app) {return Err(RegistryError::InvalidApp);}
        if !self.channels.contains_key(&id) {return Err(RegistryError::NoSuchChannel);}
        let old=self.app_owner.get(app).copied();
        if old==Some(id) {return Ok(old);}
        if let Some(previous)=old {
            if let Some(channel)=self.channels.get_mut(&previous) {channel.applications.remove(app);}
        }
        self.channels.get_mut(&id).unwrap().applications.insert(app.into());
        self.app_owner.insert(app.into(),id);
        Ok(old)
    }
    pub fn unassign(&mut self,app:&str)->Result<Option<u64>,RegistryError> {
        if !is_valid_app(app) {return Err(RegistryError::InvalidApp);}
        let old=self.app_owner.remove(app);
        if let Some(id)=old {if let Some(channel)=self.channels.get_mut(&id){channel.applications.remove(app);}}
        Ok(old)
    }
    /// Deliberately refuse deleting nonempty channels until their streams
    /// have been explicitly moved to a different channel or unassigned.
    pub fn delete_empty(&mut self,id:u64)->Result<Channel,RegistryError> {
        let ch=self.channels.get(&id).ok_or(RegistryError::NoSuchChannel)?;
        if !ch.applications.is_empty() {return Err(RegistryError::OccupiedChannel);}
        Ok(self.channels.remove(&id).unwrap())
    }
    pub fn verify(&self)->bool {
        self.channels.values().all(|c| {
            c.applications.iter().all(|app|self.owner(app)==Some(c.id))
        }) && self.app_owner.iter().all(|(app,id)|{
            self.channels.get(id).is_some_and(|c|c.applications.contains(app))
        })
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn moves_apps_atomically(){
        let mut r=Registry::new();let a=r.create("Música").unwrap();let b=r.create("Sistema").unwrap();
        r.assign(a,"vlc").unwrap();r.assign(a,"spotify").unwrap();
        assert_eq!(r.assign(b,"vlc"),Ok(Some(a)));
        assert_eq!(r.owner("vlc"),Some(b)); assert_eq!(r.owner("spotify"),Some(a));
        assert!(r.verify());
    }
    #[test] fn renaming_does_not_change_endpoint(){
        let mut r=Registry::new();let id=r.create("Browser").unwrap();
        let sink=r.channel(id).unwrap().sink_name.clone();
        r.rename(id,"Navegador pessoal").unwrap();
        assert_eq!(sink,r.channel(id).unwrap().sink_name);
    }
    #[test] fn forbids_deleting_assigned_channels(){
        let mut r=Registry::new();let id=r.create("Music").unwrap();
        r.assign(id,"vlc").unwrap();
        assert_eq!(r.delete_empty(id),Err(RegistryError::OccupiedChannel));
        r.unassign("vlc").unwrap();r.delete_empty(id).unwrap();
        assert!(r.verify());
    }
    #[test] fn rejected_target_preserves_assignment(){
        let mut r=Registry::new();let id=r.create("Music").unwrap();
        r.assign(id,"vlc").unwrap();
        assert_eq!(r.assign(999,"vlc"),Err(RegistryError::NoSuchChannel));
        assert_eq!(r.owner("vlc"),Some(id));
    }
    #[test] fn ids_not_recycled(){
        let mut r=Registry::new();let first=r.create("One").unwrap();
        r.delete_empty(first).unwrap();
        let next=r.create("Two").unwrap();
        assert_ne!(first,next);
    }
}


/// Versioned, bounded, text-safe persistence format. All user text is hex-encoded
/// UTF-8 so tabs/newlines cannot inject extra records. The caller is responsible
/// for atomic file replacement (write temp, fsync, rename) off the audio thread.
#[derive(Debug,Clone,PartialEq,Eq)]
pub enum SnapshotError {
    TooLarge, InvalidHeader, InvalidRecord, InvalidUtf8,
    InvalidIdentifier, DuplicateChannel, DuplicateApplication,
    DuplicateTitle, InvalidNextId,
}
const MAX_SNAPSHOT_SIZE:usize=256*1024;
fn hex_encode(text:&str)->String {
    const HEX:&[u8;16]=b"0123456789abcdef";
    let mut out=String::with_capacity(text.len()*2);
    for byte in text.bytes() {
        out.push(HEX[(byte>>4) as usize] as char);
        out.push(HEX[(byte&15) as usize] as char);
    }
    out
}
fn hex_decode(s:&str)->Result<String,SnapshotError> {
    fn nibble(b:u8)->Option<u8> {
        match b {b'0'..=b'9'=>Some(b-b'0'),b'a'..=b'f'=>Some(b-b'a'+10),_=>None}
    }
    let bytes=s.as_bytes();
    if bytes.len()%2!=0 || bytes.len()>256 {return Err(SnapshotError::InvalidRecord);}
    let mut decoded=Vec::with_capacity(bytes.len()/2);
    for pair in bytes.chunks_exact(2) {
        decoded.push((nibble(pair[0]).ok_or(SnapshotError::InvalidRecord)?<<4)
            | nibble(pair[1]).ok_or(SnapshotError::InvalidRecord)?);
    }
    String::from_utf8(decoded).map_err(|_|SnapshotError::InvalidUtf8)
}
impl Registry {
    /// Export at a control-plane checkpoint, not from a PipeWire processing callback.
    pub fn snapshot(&self)->String {
        let mut output=format!("BAM-CHANNELS-1\t{}\n",self.next_id);
        for channel in self.channels.values() {
            output.push_str(&format!("C\t{}\t{}\n",channel.id,hex_encode(&channel.title)));
            for app in &channel.applications {
                output.push_str(&format!("A\t{}\t{}\n",channel.id,hex_encode(app)));
            }
        }
        output
    }
    /// Parse fully before producing a new Registry: never mutates a working one
    /// on corrupt files. Names/IDs are stable across restarts.
    pub fn from_snapshot(content:&str)->Result<Self,SnapshotError> {
        if content.len()>MAX_SNAPSHOT_SIZE {return Err(SnapshotError::TooLarge);}
        let mut lines=content.lines();
        let header=lines.next().ok_or(SnapshotError::InvalidHeader)?;
        let (version,next_string)=header.split_once('\t').ok_or(SnapshotError::InvalidHeader)?;
        if version!="BAM-CHANNELS-1" {return Err(SnapshotError::InvalidHeader);}
        let next=next_string.parse::<u64>().map_err(|_|SnapshotError::InvalidNextId)?;
        if next==0 {return Err(SnapshotError::InvalidNextId);}
        let mut result=Registry::new();
        let mut pending_apps=Vec::<(u64,String)>::new();
        for line in lines {
            let mut fields=line.split('\t');
            let kind=fields.next().ok_or(SnapshotError::InvalidRecord)?;
            let id=fields.next().ok_or(SnapshotError::InvalidRecord)?
                .parse::<u64>().map_err(|_|SnapshotError::InvalidIdentifier)?;
            let payload=fields.next().ok_or(SnapshotError::InvalidRecord)?;
            if id==0 || fields.next().is_some() {return Err(SnapshotError::InvalidRecord);}
            let decoded=hex_decode(payload)?;
            match kind {
                "C" => {
                    if result.channels.len()>=MAX_CHANNELS {return Err(SnapshotError::TooLarge);}
                    if decoded.trim().is_empty() || decoded.len()>128 ||
                        decoded.chars().any(char::is_control) {return Err(SnapshotError::InvalidRecord);}
                    if result.channels.values().any(|c|c.title.eq_ignore_ascii_case(&decoded)){
                        return Err(SnapshotError::DuplicateTitle);
                    }
                    let channel=Channel {
                        id, title:decoded, sink_name:sink_for(id),
                        applications:BTreeSet::new(),
                    };
                    if result.channels.insert(id,channel).is_some() {
                        return Err(SnapshotError::DuplicateChannel);
                    }
                },
                "A" => {
                    if !is_valid_app(&decoded) {return Err(SnapshotError::InvalidRecord);}
                    pending_apps.push((id,decoded));
                },
                _ => return Err(SnapshotError::InvalidRecord),
            }
        }
        for (id,app) in pending_apps {
            if !result.channels.contains_key(&id) {return Err(SnapshotError::InvalidIdentifier);}
            if result.app_owner.contains_key(&app) {return Err(SnapshotError::DuplicateApplication);}
            result.app_owner.insert(app.clone(),id);
            result.channels.get_mut(&id).unwrap().applications.insert(app);
        }
        if result.channels.keys().next_back().is_some_and(|id|next<=*id) {
            return Err(SnapshotError::InvalidNextId);
        }
        result.next_id=next;
        if !result.verify() {return Err(SnapshotError::InvalidRecord);}
        Ok(result)
    }
}
#[cfg(test)]
mod snapshot_tests {
    use super::*;
    #[test]
    fn roundtrip_preserves_ids_unicode_names_and_multi_app() {
        let mut original=Registry::new();
        let a=original.create("Música ♫").unwrap();
        let b=original.create("Navegador").unwrap();
        original.assign(a,"vlc").unwrap();
        original.assign(a,"spotify").unwrap();
        original.assign(b,"zen").unwrap();
        let persisted=original.snapshot();
        let mut restored=Registry::from_snapshot(&persisted).unwrap();
        assert_eq!(persisted,restored.snapshot());
        assert_eq!(restored.owner("spotify"),Some(a));
        assert_eq!(restored.channel(a).unwrap().sink_name,sink_for(a));
        let next=restored.create("Sistema").unwrap();
        assert!(next>b);
    }
    #[test]
    fn corrupted_snapshot_never_applies_partially() {
        let mut r=Registry::new();
        let id=r.create("Música").unwrap();
        let snapshot=r.snapshot();
        assert!(Registry::from_snapshot(&(snapshot+"A\t999\t766c63\n")).is_err());
        assert_eq!(r.channel(id).unwrap().title,"Música");
    }
    #[test]
    fn duplicate_app_is_rejected() {
        let text="BAM-CHANNELS-1\t3\nC\t1\t4f6e65\nC\t2\t54776f\nA\t1\t766c63\nA\t2\t766c63\n";
        assert!(matches!(Registry::from_snapshot(text),Err(SnapshotError::DuplicateApplication)));
    }
    #[test]
    fn old_id_is_never_reused_after_restart() {
        let mut r=Registry::new();
        let a=r.create("Music").unwrap();
        r.delete_empty(a).unwrap();
        let mut loaded=Registry::from_snapshot(&r.snapshot()).unwrap();
        assert!(loaded.create("System").unwrap()>a);
    }
}
