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
fn valid_app(app:&str)->bool {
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
        if !valid_app(app) {return Err(RegistryError::InvalidApp);}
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
        if !valid_app(app) {return Err(RegistryError::InvalidApp);}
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
