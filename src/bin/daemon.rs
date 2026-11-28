//! Local BAM daemon. Default is model-only; --native opts into the
//! persistent experimental PipeWire control path.
use std::{
    io::{self, BufReader},
    os::unix::{net::UnixListener, fs::{DirBuilderExt, PermissionsExt}},
    path::PathBuf,
    time::Duration,
};
use bam_core::{engine::Engine, ipc};
#[cfg(feature="native")]
use bam_core::native::NativeSession;

fn main() -> io::Result<()> {
    let args:Vec<_> = std::env::args().skip(1).collect();
    if args.iter().any(|a|a!="--native") {
        return Err(io::Error::new(io::ErrorKind::InvalidInput,"Only --native is supported"));
    }
    let native_mode = args.iter().any(|a|a=="--native");
    #[cfg(not(feature="native"))]
    if native_mode {
        return Err(io::Error::new(io::ErrorKind::Unsupported,"Rebuild with --features native"));
    }
    #[cfg(feature="native")]
    let mut native = if native_mode {
        Some(NativeSession::connect().map_err(io::Error::other)?)
    } else { None };
    let runtime=std::env::var_os("XDG_RUNTIME_DIR")
        .ok_or_else(||io::Error::new(io::ErrorKind::NotFound,"XDG_RUNTIME_DIR missing"))?;
    let folder = if native_mode { "bam-rust-native-alpha" } else { "bam-rust-alpha" };
    let dir = PathBuf::from(runtime).join(folder);
    std::fs::DirBuilder::new().mode(0o700).create(&dir)
        .or_else(|e| if e.kind()==io::ErrorKind::AlreadyExists {Ok(())}else{Err(e)})?;
    let meta=std::fs::symlink_metadata(&dir)?;
    if !meta.is_dir() || meta.permissions().mode() & 0o077 != 0 {
        return Err(io::Error::new(io::ErrorKind::PermissionDenied,"unsafe runtime directory"));
    }
    let path=dir.join("control.sock");
    let listener=UnixListener::bind(&path)?;
    std::fs::set_permissions(&path,std::fs::Permissions::from_mode(0o600))?;
    let mut engine=Engine::default();
    for incoming in listener.incoming() {
        let mut stream=incoming?;
        stream.set_read_timeout(Some(Duration::from_millis(500)))?;
        stream.set_write_timeout(Some(Duration::from_millis(1000)))?;
        let reader=stream.try_clone()?;
        let mut reader=BufReader::new(reader);
        #[cfg(feature="native")]
        if let Some(ref mut client)=native {
            if let Err(e)=ipc::serve_one_native(&mut reader,&mut stream,&mut engine,client) {
                eprintln!("Native IPC: {e}");
            }
            continue;
        }
        if let Err(e)=ipc::serve_one(&mut reader,&mut stream,&mut engine) {
            eprintln!("IPC: {e}");
        }
    }
    Ok(())
}
