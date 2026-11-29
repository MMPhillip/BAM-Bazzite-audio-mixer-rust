//! Crash-conscious persistence for BAM's Rust channel registry.
//! Filesystem operations run on a control/storage thread, never in a PipeWire callback.
//! No global device changes, no shell commands and no Python dependencies.
use crate::channel_registry::{Registry, SnapshotError};
use std::{
    fs::{self, File, OpenOptions},
    io::{self, Read, Write},
    path::{Path, PathBuf},
};
#[cfg(unix)]
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};

const MAX_FILE_BYTES: u64 = 256 * 1024;
const FILENAME: &str = "channels-v1.bam";
const TEMP_FILENAME: &str = ".channels-v1.bam.tmp";

#[derive(Debug)]
pub enum StorageError {
    Io(io::Error),
    Snapshot(SnapshotError),
    UnsafePath,
    TooLarge,
}
impl std::fmt::Display for StorageError {
    fn fmt(&self,f:&mut std::fmt::Formatter<'_>)->std::fmt::Result {
        match self {
            StorageError::Io(e)=>write!(f,"state filesystem error: {e}"),
            StorageError::Snapshot(e)=>write!(f,"invalid channel snapshot: {e:?}"),
            StorageError::UnsafePath=>write!(f,"unsafe channel state path or permissions"),
            StorageError::TooLarge=>write!(f,"channel snapshot too large"),
        }
    }
}
impl std::error::Error for StorageError {}
impl From<io::Error> for StorageError {
    fn from(value:io::Error)->Self { Self::Io(value) }
}
impl From<SnapshotError> for StorageError {
    fn from(value:SnapshotError)->Self { Self::Snapshot(value) }
}
pub struct ChannelStore { root:PathBuf }
impl ChannelStore {
    /// root should be an app-specific directory under XDG_STATE_HOME.
    pub fn new(root:impl AsRef<Path>)->Self {
        Self { root:root.as_ref().to_path_buf() }
    }
    fn ensure_directory(&self)->Result<(),StorageError> {
        let existed=self.root.exists();
        fs::create_dir_all(&self.root)?;
        if !existed {
            #[cfg(unix)]
            fs::set_permissions(&self.root,fs::Permissions::from_mode(0o700))?;
        }
        let metadata=fs::symlink_metadata(&self.root)?;
        if !metadata.is_dir() || metadata.file_type().is_symlink() {
            return Err(StorageError::UnsafePath);
        }
        #[cfg(unix)]
        {
            if metadata.permissions().mode() & 0o077 != 0 {
                // Deliberately don't chmod an existing directory: ownership and
                // content may belong to someone other than this process.
                return Err(StorageError::UnsafePath);
            }
        }
        Ok(())
    }
    fn target(&self)->PathBuf { self.root.join(FILENAME) }
    fn staging(&self)->PathBuf { self.root.join(TEMP_FILENAME) }
    pub fn load(&self)->Result<Option<Registry>,StorageError> {
        self.ensure_directory()?;
        let target=self.target();
        let metadata=match fs::symlink_metadata(&target) {
            Ok(v)=>v,
            Err(e) if e.kind()==io::ErrorKind::NotFound =>return Ok(None),
            Err(e)=>return Err(e.into()),
        };
        if !metadata.file_type().is_file() || metadata.file_type().is_symlink() {
            return Err(StorageError::UnsafePath);
        }
        if metadata.len()>MAX_FILE_BYTES {return Err(StorageError::TooLarge);}
        let mut file=File::open(&target)?;
        let mut content=String::new();
        file.take(MAX_FILE_BYTES+1).read_to_string(&mut content)?;
        if content.len() as u64 > MAX_FILE_BYTES {return Err(StorageError::TooLarge);}
        Ok(Some(Registry::from_snapshot(&content)?))
    }
    pub fn save(&self,registry:&Registry)->Result<(),StorageError> {
        self.ensure_directory()?;
        let target=self.target();
        if let Ok(meta)=fs::symlink_metadata(&target) {
            if !meta.is_file() || meta.file_type().is_symlink() {
                return Err(StorageError::UnsafePath);
            }
        }
        let content=registry.snapshot();
        if content.len() as u64 > MAX_FILE_BYTES {return Err(StorageError::TooLarge);}
        let staging=self.staging();
        // A stale staging file is not blindly overwritten. This also ensures
        // concurrent writers don't silently trample a pending transaction.
        let mut opts=OpenOptions::new();
        opts.write(true).create_new(true);
        #[cfg(unix)] opts.mode(0o600);
        let mut f=opts.open(&staging)?;
        let result=(|| -> io::Result<()> {
            f.write_all(content.as_bytes())?;
            f.sync_all()?;
            fs::rename(&staging,&target)?;
            File::open(&self.root)?.sync_all()?;
            Ok(())
        })();
        if result.is_err() {
            // This writer owns staging because it used create_new.
            let _=fs::remove_file(&staging);
        }
        result?;
        Ok(())
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime,UNIX_EPOCH};
    fn temp_root()->PathBuf {
        let nonce=SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        std::env::temp_dir().join(format!("bam-channel-store-{}-{nonce}",std::process::id()))
    }
    #[test] fn save_load_preserves_names_and_assignments() {
        let dir=temp_root();fs::create_dir(&dir).unwrap();
        #[cfg(unix)] fs::set_permissions(&dir,fs::Permissions::from_mode(0o700)).unwrap();
        let store=ChannelStore::new(&dir);
        let mut r=Registry::new();
        let id=r.create("Música").unwrap();
        r.assign(id,"vlc").unwrap();
        store.save(&r).unwrap();
        let loaded=store.load().unwrap().unwrap();
        assert_eq!(loaded.owner("vlc"),Some(id));
        assert_eq!(loaded.channel(id).unwrap().title,"Música");
        fs::remove_dir_all(dir).unwrap();
    }
    #[test] fn corrupted_file_cannot_replace_live_registry() {
        let dir=temp_root();fs::create_dir(&dir).unwrap();
        #[cfg(unix)] fs::set_permissions(&dir,fs::Permissions::from_mode(0o700)).unwrap();
        let store=ChannelStore::new(&dir);
        fs::write(store.target(),"bad data").unwrap();
        assert!(matches!(store.load(),Err(StorageError::Snapshot(_))));
        fs::remove_dir_all(dir).unwrap();
    }
    #[test] fn leftover_staging_file_blocks_save() {
        let dir=temp_root();fs::create_dir(&dir).unwrap();
        #[cfg(unix)] fs::set_permissions(&dir,fs::Permissions::from_mode(0o700)).unwrap();
        let store=ChannelStore::new(&dir);
        fs::write(store.staging(),"stale").unwrap();
        assert!(matches!(store.save(&Registry::new()),Err(StorageError::Io(_))));
        assert_eq!(fs::read(store.staging()).unwrap(),b"stale");
        fs::remove_dir_all(dir).unwrap();
    }
}