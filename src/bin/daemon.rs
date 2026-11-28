//! Experimental local model daemon. Does not change the audio server.
use std::{io::{self,BufReader},os::unix::{net::UnixListener,fs::{DirBuilderExt,PermissionsExt}},path::PathBuf,time::Duration};
use bam_core::{engine::Engine,ipc};
fn main()->io::Result<()> {
    let runtime=std::env::var_os("XDG_RUNTIME_DIR").ok_or_else(||io::Error::new(io::ErrorKind::NotFound,"XDG_RUNTIME_DIR missing"))?;
    let dir=PathBuf::from(runtime).join("bam-rust-alpha");
    std::fs::DirBuilder::new().mode(0o700).create(&dir).or_else(|e|if e.kind()==io::ErrorKind::AlreadyExists {Ok(())}else{Err(e)})?;
    let meta=std::fs::symlink_metadata(&dir)?;
    if !meta.is_dir() || meta.permissions().mode() & 0o077 != 0 {return Err(io::Error::new(io::ErrorKind::PermissionDenied,"unsafe runtime directory"));}
    let path=dir.join("control.sock");
    let listener=UnixListener::bind(&path)?;
    std::fs::set_permissions(&path,std::fs::Permissions::from_mode(0o600))?;
    let mut engine=Engine::default();
    for incoming in listener.incoming(){
        let mut stream=incoming?;
        if stream.set_read_timeout(Some(Duration::from_millis(500))).is_err() || stream.set_write_timeout(Some(Duration::from_millis(500))).is_err(){continue;}
        let reader=stream.try_clone()?;
        if let Err(e)=ipc::serve_one(&mut BufReader::new(reader),&mut stream,&mut engine){eprintln!("IPC: {e}");}
    }
    Ok(())
}
