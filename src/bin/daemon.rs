//! Local BAM daemon. Model-only by default. --native enables isolated,
//! experimental PipeWire stream control and automatic connection recovery.
use std::{
    io::{self, BufReader},
    os::{fd::AsRawFd, unix::{
        fs::{DirBuilderExt, FileTypeExt, MetadataExt, PermissionsExt},
        net::{UnixListener, UnixStream},
    }},
    path::{Path, PathBuf},
    time::Duration,
};
use bam_core::{engine::Engine, ipc};
#[cfg(feature="native")]
use bam_core::native::ResilientNative;
#[cfg(feature="pulse")]
use bam_core::{pulse::ResilientPulse,pulse_ipc};
#[cfg(feature="pulse")]
use std::sync::atomic::{AtomicBool, Ordering};

#[cfg(feature="pulse")]
static STOP_REQUESTED:AtomicBool=AtomicBool::new(false);
#[cfg(feature="pulse")]
extern "C" fn stop_signal(_:libc::c_int) {
    STOP_REQUESTED.store(true,Ordering::Relaxed);
}

struct SocketGuard { path: PathBuf, inode: u64 }
impl Drop for SocketGuard {
    fn drop(&mut self) {
        if let Ok(meta) = std::fs::symlink_metadata(&self.path) {
            if meta.file_type().is_socket() && meta.ino() == self.inode {
                let _ = std::fs::remove_file(&self.path);
            }
        }
    }
}
fn bind_socket(path: &Path) -> io::Result<(UnixListener, SocketGuard)> {
    let listener = match UnixListener::bind(path) {
        Ok(listener) => listener,
        Err(error) if error.kind() == io::ErrorKind::AddrInUse => {
            let meta = std::fs::symlink_metadata(path)?;
            if !meta.file_type().is_socket() {
                return Err(io::Error::new(io::ErrorKind::AlreadyExists,
                                          "IPC path exists and is not a Unix socket"));
            }
            if UnixStream::connect(path).is_ok() {
                return Err(io::Error::new(io::ErrorKind::AddrInUse,
                                          "another BAM daemon is listening"));
            }
            // The 0700 directory is owned by the current user.
            std::fs::remove_file(path)?;
            UnixListener::bind(path)?
        }
        Err(error) => return Err(error),
    };
    std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o600))?;
    let inode=std::fs::symlink_metadata(path)?.ino();
    Ok((listener,SocketGuard{path:path.to_owned(),inode}))
}
fn main() -> io::Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    if args.len()>1 || args.iter().any(|a| a!="--native" && a!="--pulse") {
        return Err(io::Error::new(io::ErrorKind::InvalidInput,
                                  "Use --native OR --pulse, not both"));
    }
    let native_mode = args.first().is_some_and(|a|a=="--native");
    let pulse_mode = args.first().is_some_and(|a|a=="--pulse");
    #[cfg(not(feature="native"))]
    if native_mode {
        return Err(io::Error::new(io::ErrorKind::Unsupported,"Rebuild with --features native"));
    }
    #[cfg(feature="native")]
    let mut native = if native_mode { Some(ResilientNative::new()) } else { None };
    #[cfg(not(feature="pulse"))]
    if pulse_mode {
        return Err(io::Error::new(io::ErrorKind::Unsupported,"Rebuild with --features pulse"));
    }
    #[cfg(feature="pulse")]
    let mut pulse = if pulse_mode { Some(ResilientPulse::new()) } else { None };
    #[cfg(feature="pulse")]
    if pulse_mode {
        // A graceful SIGTERM/SIGINT drops the pulse session, unloading only
        // this daemon's own null-sink and loopback modules.
        unsafe {
            libc::signal(libc::SIGTERM,stop_signal as libc::sighandler_t);
            libc::signal(libc::SIGINT,stop_signal as libc::sighandler_t);
        }
    }

    let runtime=std::env::var_os("XDG_RUNTIME_DIR")
        .ok_or_else(||io::Error::new(io::ErrorKind::NotFound,"XDG_RUNTIME_DIR missing"))?;
    let folder = if native_mode { "bam-rust-native-alpha" }
        else if pulse_mode { "bam-rust-pulse-alpha" }
        else { "bam-rust-alpha" };
    let dir=PathBuf::from(runtime).join(folder);
    std::fs::DirBuilder::new().mode(0o700).create(&dir)
        .or_else(|e| if e.kind()==io::ErrorKind::AlreadyExists { Ok(()) } else { Err(e) })?;
    let meta=std::fs::symlink_metadata(&dir)?;
    if !meta.is_dir() || meta.permissions().mode() & 0o077 != 0 ||
        meta.uid() != unsafe { libc::geteuid() } {
        return Err(io::Error::new(io::ErrorKind::PermissionDenied,
                                  "IPC runtime directory is unsafe"));
    }
    let path=dir.join("control.sock");
    let (listener,_guard)=bind_socket(&path)?;
    let mut engine=Engine::default();
    loop {
        #[cfg(feature="pulse")]
        if pulse_mode && STOP_REQUESTED.load(Ordering::Relaxed) { break; }
        #[cfg(feature="native")]
        if let Some(client)=native.as_mut() {
            client.maintain(); // heartbeat + bounded reconnect while IPC is idle
        }
        #[cfg(feature="pulse")]
        if let Some(client)=pulse.as_mut() {
            client.maintain();
        }
        let mut fd=libc::pollfd { fd: listener.as_raw_fd(), events: libc::POLLIN, revents: 0 };
        let ready=unsafe { libc::poll(&mut fd,1,200) };
        if ready<0 {
            let error=io::Error::last_os_error();
            if error.kind()==io::ErrorKind::Interrupted { continue; }
            return Err(error);
        }
        if ready==0 { continue; }
        if fd.revents & (libc::POLLERR | libc::POLLHUP | libc::POLLNVAL) != 0 {
            return Err(io::Error::other("IPC listener poll error"));
        }
        if fd.revents & libc::POLLIN == 0 { continue; }
        let (mut stream,_address)=listener.accept()?;
        stream.set_read_timeout(Some(Duration::from_millis(500)))?;
        stream.set_write_timeout(Some(Duration::from_millis(1000)))?;
        let reader=stream.try_clone()?;
        let mut reader=BufReader::new(reader);
        #[cfg(feature="native")]
        if let Some(client)=native.as_mut() {
            if let Err(e)=ipc::serve_one_native(&mut reader,&mut stream,&mut engine,client) {
                eprintln!("Native IPC: {e}");
            }
            continue;
        }
        #[cfg(feature="pulse")]
        if let Some(client)=pulse.as_mut() {
            if let Err(e)=pulse_ipc::serve_one_pulse(&mut reader,&mut stream,&mut engine,client) {
                eprintln!("Pulse IPC: {e}");
            }
            continue;
        }
        if let Err(e)=ipc::serve_one(&mut reader,&mut stream,&mut engine) {
            eprintln!("IPC: {e}");
        }
        }
    Ok(())
}
