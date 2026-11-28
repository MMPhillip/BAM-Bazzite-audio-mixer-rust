//! Integration smoke-test for daemon IPC lifetime and recovery after a crash.
//! Never touches audio devices or requires a running PipeWire server.
#![cfg(target_os = "linux")]
use std::{
    io::{Read, Write},
    os::unix::{fs::FileTypeExt, net::UnixStream},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    time::{Duration, SystemTime, UNIX_EPOCH},
};
fn launch(runtime: &Path) -> Child {
    Command::new(env!("CARGO_BIN_EXE_bam-daemon"))
        .env("XDG_RUNTIME_DIR", runtime)
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn().expect("launch bam-daemon")
}
fn ping(socket: &Path) -> String {
    let mut stream=UnixStream::connect(socket).expect("daemon socket ready");
    stream.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
    stream.write_all(b"ping\n").unwrap();
    let mut bytes=String::new();
    stream.read_to_string(&mut bytes).unwrap();
    bytes
}
fn await_socket(socket: &Path) {
    for _ in 0..100 {
        if UnixStream::connect(socket).is_ok() {return;}
        std::thread::sleep(Duration::from_millis(25));
    }
    panic!("socket never became ready: {}",socket.display());
}
struct ChildGuard(Child);
impl Drop for ChildGuard {
    fn drop(&mut self) { let _=self.0.kill(); let _=self.0.wait(); }
}
#[test]
fn model_daemon_recovers_stale_socket() {
    let unique=SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
    let dir=std::env::temp_dir().join(format!("bam-daemon-ci-{}-{}",std::process::id(),unique));
    std::fs::create_dir(&dir).unwrap();
    let socket:PathBuf=dir.join("bam-rust-alpha/control.sock");
    {
        let _first=ChildGuard(launch(&dir));
        await_socket(&socket);
        assert_eq!(ping(&socket),"OK model-only\n");
    }
    // The old daemon was killed without removing its filesystem socket.
    assert!(std::fs::symlink_metadata(&socket).unwrap().file_type().is_socket());
    {
        let _second=ChildGuard(launch(&dir));
        await_socket(&socket);
        assert_eq!(ping(&socket),"OK model-only\n");
    }
    std::fs::remove_dir_all(dir).unwrap();
}
